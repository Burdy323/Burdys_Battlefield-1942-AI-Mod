"""s8t339 TILED SCENE QUERIES (USER 2026-12-04, bf1918_broodseinde: 'The bots did not use the vehicles nor most of the emplacements').

FACT [V bf42ai.c vehList / kitList]: 'vehs cx cz r' and 'gkits cx cz r' run ONE scene sphere query (mask 0x400, centre at the terrain height under
(cx, cz)) and reply in ONE datagram (pktEnd, 60000 byte buffer): 'X n=N', then rows; more than 16384 query results -> 'X err results' and no rows at
all; vehs stops after 64 vehicle roots ('vehs entries=E roots=R'), gkits after 120 kits ('gkits found=F'). The sphere matches entry points; a V row
prints the vehicle ROOT's position (a ship's deck gun entry can be 40-120 m from it). 'ping X' -> 'pong X' (bf42ai.c 1258), answered in command order.
FACT [V Broodseinde logs 2026-12-03]: veh_rows 0 in 1781 vehicle lists all round with the whole-map circle (r 1508 m) - a dense trench map
(4912 objects in one 69 m 'objs' sphere): the brain saw no vehicle, so no crew, no vehicle gun and no artillery piece was ever used.

RULE (switch vehtiles) [D]: the whole-map circle stays while its replies are complete (no change on maps that fit). A reply with
'err results' or a full row cap turns the list into a quadtree of square tiles over the play area (the query sphere circumscribes the square
plus DY_M up and down): the four quadrants first, and a tile whose reply overflows splits into four again (down to MIN_H half side, at most
MAX_TILES). So the coarsest tiles that fit are found by the game's own answers - any map, any mod.
Review s8t339: every request is tagged - 'ping tq<cmd> <seq>' goes out just before it, and the pong names the request the next reply belongs
to (UDP loses datagrams; a FIFO guess shifted by one lost reply gave every tile its neighbour's answer). A reply without a pong in front is an
orphan: its rows are merged, nothing is dropped, no tile is marked fresh or split.
Second review s8t339: a closing 'ping tq<cmd> e<seq>' follows each request - a reply counts for request <seq> only between its two pongs (reply k
and pong k+1 both lost no longer gives tile k the reply of tile k+1). A tile's t_ok is the time its request went OUT (a list 'newer than the
key press' must have been asked after the press, not only received after it).
MERGE: rows go into one NEW table. Each row has a HOME tile = the tile whose reply listed it last. A static row is dropped when its home tile's
complete reply lacks it (not by geometry: a big vehicle is found by its entry points, a kit on a tile edge by the neighbour tile too); a
crewed / moving row only when it was not seen for row_max(); any row not seen for row_max() is dropped. A split tile hands its rows to the
child holding their last position. row_max() = 2.5 real tile cycles (the round-robin slots the tiles really got, hot tiles take up to half).
fresh_t(x, z, key) = the last complete reply of the row's HOME tile (the only reply that can drop it; second review: the oldest of every tile
whose sphere reaches the spot waited a whole round-robin cycle for neighbours that can never drop it). A row homed in a tile cut at its row cap
at the smallest size gets no verdict (absent rows are never dropped there); a row with no home -> the oldest reply among the tiles whose sphere
reaches (x, z), blind tiles left out. A watched row's home tile is asked first."""
import math

MIN_H = 28.0          # [D] smallest tile half side
MAX_TILES = 256       # [D] no more splits past this many tiles
DY_M = 25.0           # [D] review s8t339: the sphere reaches this far above / below the ground at the tile centre over the whole square (ridges, storeys)
ROW_MIN_S = 4.0       # [D] a merged row not seen this long (or 2.5 real tile cycles when longer) is dropped
TAG_KEEP = 64         # [D] request tags remembered (pongs not seen this many requests later are gone)
SQ2 = math.sqrt(2.0)


def _int(s):
    try: return int(s)
    except (TypeError, ValueError): return None


class Rep:
    """one parsed reply: tile (dict, None = the whole circle / unknown), status ok / full / over / fail / mixed, replace (the rows ARE the table:
    whole circle, complete), drop_tile (a tile whose complete reply lets absent rows homed in it be dropped), header numbers"""
    __slots__ = ("tile", "status", "replace", "drop_tile", "n", "cnt", "err")

    def __init__(self, tile, status, replace, drop_tile, n, cnt, err):
        self.tile, self.status, self.replace, self.drop_tile, self.n, self.cnt, self.err = tile, status, replace, drop_tile, n, cnt, err


class TileQuery:
    def __init__(self, ctx, cmd, row, cap, centre, radius, area=None, on=True, tag="VEHQ", per_poll=8, poll_s=0.5):
        self.ctx, self.cmd, self.row, self.cap, self.on, self.tag = ctx, cmd, row, cap, on, tag
        self.cn = tag.lower()   # counter prefix (vehq_ / kitq_)
        self.whole = (float(centre[0]), float(centre[1]), float(radius))
        if area: x0, z0, x1, z1 = area
        else: h_ = radius / SQ2; x0, z0, x1, z1 = centre[0] - h_, centre[1] - h_, centre[0] + h_, centre[1] + h_
        self._nid = 0
        self.root = self._tile((x0 + x1) / 2.0, (z0 + z1) / 2.0, max(x1 - x0, z1 - z0) / 2.0, 0)
        self.mode = "whole"; self.tiles = []; self.rr = 0; self.per_poll = max(1, int(per_poll)); self.poll_s = poll_s; self.rr_slots = self.per_poll
        self.seq = 0; self.tags = {}; self.expect = None; self.ptag = f"pong tq{cmd} "
        self.t_ok_whole = -1e9; self.seen = {}; self.home = {}; self.rpos = {}
        self.n_rep = 0; self.n_over = 0; self.n_full = 0; self.n_fail = 0; self.n_lost = 0; self.n_orphan = 0; self.n_wide = 0
        self.n_log = 0; self.blind = set()
        try: ctx.on(self.ptag, self._pong)
        except Exception: pass

    def _inc(self, k):
        try: self.ctx.inc(f"{self.cn}_{k}")
        except Exception: pass

    def _tile(self, x, z, h, d):
        self._nid += 1
        return dict(x=x, z=z, h=h, d=d, t_ok=-1e9, t_send=-1e9, id=self._nid)

    # ---- geometry ----
    @staticmethod
    def radius(t): return math.sqrt((t["h"] * SQ2) ** 2 + DY_M * DY_M) + 2.0

    @staticmethod
    def inside(t, x, z, inset=0.0): return abs(x - t["x"]) <= t["h"] - inset and abs(z - t["z"]) <= t["h"] - inset

    def tile_at(self, x, z):
        for t in self.tiles:
            if self.inside(t, x, z): return t
        return None

    def _by_id(self, tid):
        for t in self.tiles:
            if t["id"] == tid: return t
        return None

    def fresh_t(self, x, z, key=None):
        """the send time of the last complete reply that could have dropped row 'key' at (x, z): its home tile's; no home -> the oldest among
        the tiles whose sphere reaches (x, z), blind tiles left out (whole mode: the last complete whole-map reply)"""
        if self.mode == "whole": return self.t_ok_whole
        if key is not None:
            hid = self.home.get(key)
            t = self._by_id(hid) if hid is not None else None
            if t is not None: return -1e9 if t.get("cut") else t["t_ok"]
        ts = [t["t_ok"] for t in self.tiles if not t.get("blind") and math.hypot(x - t["x"], z - t["z"]) <= self.radius(t)]
        return min(ts) if ts else -1e9

    def cycle_s(self):
        if self.mode == "whole": return self.poll_s
        n = len(self.tiles)
        if n <= self.per_poll: return self.poll_s
        return math.ceil(n / float(max(1, self.rr_slots))) * self.poll_s

    def row_max(self): return max(ROW_MIN_S, 2.5 * self.cycle_s())

    def _log(self, msg):
        try: self.ctx.log(f"{self.tag} {msg}")
        except Exception: pass

    def _split(self, t):
        h = t["h"] / 2.0
        return [self._tile(t["x"] + sx * h, t["z"] + sz * h, h, t.get("d", 0) + 1) for sx in (-1, 1) for sz in (-1, 1)]

    # ---- requests ----
    def _ask(self, tile, x, z, r, now):
        self.seq += 1; self.tags[self.seq] = (tile, now)
        if len(self.tags) > TAG_KEEP:
            for s in sorted(self.tags)[:len(self.tags) - TAG_KEEP]: self.tags.pop(s, None)
        self.ctx.send(f"ping tq{self.cmd} {self.seq}"); self.ctx.send(f"{self.cmd} {x:.1f} {z:.1f} {r:.0f}"); self.ctx.send(f"ping tq{self.cmd} e{self.seq}")

    def _pong(self, data):
        p = data.split(); w = p[2] if len(p) > 2 else ""
        if w.startswith("e"):   # second review: the closing pong of request s - its reply had to come before it
            s = _int(w[1:])
            if self.expect is not None and (s is None or self.expect[0] <= s): self.n_lost += 1; self._inc("lost"); self.expect = None
            return
        s = _int(w)
        if self.expect is not None: self.n_lost += 1; self._inc("lost")   # the reply of the last tagged request never came (nor its closing pong)
        ent = self.tags.pop(s, None) if s is not None else None
        self.expect = (s, ent) if ent is not None else None
        if s is not None:
            for q in [q for q in self.tags if q < s]: self.tags.pop(q, None)   # older requests whose pong (or the request) was lost

    def send(self, now, hot=None):
        """send this poll's requests: whole mode one circle; tile mode up to per_poll tiles - tiles that a hot point (x, z, pad) reaches first
        (at most half), then round robin. -> number sent"""
        if self.mode == "whole":
            cx, cz, r = self.whole; self._ask(None, cx, cz, r, now); return 1
        n = len(self.tiles)
        if not n: return 0
        picks = []
        if n <= self.per_poll: picks = list(self.tiles); self.rr_slots = self.per_poll
        else:
            if hot:   # (x, z, pad) or (x, z, pad, key): a watched row's home tile too (second review: the tile that can drop it)
                ids = set(self.home.get(h_[3]) for h_ in hot if len(h_) > 3 and h_[3] is not None) - {None}
                hs = [t for t in self.tiles if t["id"] in ids or any(abs(h_[0] - t["x"]) <= t["h"] + h_[2] and abs(h_[1] - t["z"]) <= t["h"] + h_[2] for h_ in hot)]
                hs.sort(key=lambda t: t["t_send"]); picks = hs[:max(1, self.per_poll // 2)]
            k = 0; nh = len(picks)
            while len(picks) < self.per_poll and k < n:
                t = self.tiles[self.rr % n]; self.rr = (self.rr + 1) % n; k += 1
                if not any(t is p for p in picks): picks.append(t)
            self.rr_slots = max(1, self.per_poll - nh)
        for t in picks:
            t["t_send"] = now; self._ask(t, t["x"], t["z"], self.radius(t), now)
        return len(picks)

    # ---- replies ----
    def reply(self, data, now):
        n = err = cnt = None; xz = []
        for line in data.splitlines():
            p = line.split()
            if not p: continue
            if p[0] == self.row:
                if len(p) > 5:
                    try: xz.append((float(p[3]), float(p[5])))
                    except ValueError: pass
                continue
            if p[0] != self.cmd or len(p) < 2: continue
            if p[1].startswith("n="): n = _int(p[1][2:])
            elif p[1] == "err": err = p[2] if len(p) > 2 else "?"
            else:
                for w in p[1:]:
                    if w.startswith("roots=") or w.startswith("found="): cnt = _int(w.split("=", 1)[1])
        status = "over" if err == "results" else "fail" if (err or n is None) else "full" if (cnt is not None and cnt >= self.cap) else "ok"
        self.n_rep += 1
        if status == "over": self.n_over += 1
        elif status == "full": self.n_full += 1
        elif status == "fail": self.n_fail += 1
        ent = self.expect[1] if self.expect is not None else None; self.expect = None
        if ent is None:   # no pong in front of it: an untagged / late reply - its rows are real, its tile unknown
            self.n_orphan += 1
            return Rep(None, "mixed", False, None, n, cnt, err)
        tile = ent[0]; t_sent = ent[1]   # second review: fresh = asked after, not received after
        if tile is not None and xz:
            r_ = self.radius(tile)
            if any(math.hypot(x - tile["x"], z - tile["z"]) > r_ + 8.0 for x, z in xz): self.n_wide += 1   # a big vehicle's root outside (found by an entry point)
        if tile is None:
            if self.mode != "whole": return Rep(None, "mixed", False, None, n, cnt, err)   # a whole-map reply still in flight at the switch
            if self.n_log < 3 or status != "ok" and self.n_log < 6:
                self.n_log += 1; self._log(f"whole-map {self.cmd} circle ({self.whole[0]:.0f},{self.whole[1]:.0f}) r {self.whole[2]:.0f}: n={n} count={cnt} err={err} -> {status}")
            if status == "ok": self.t_ok_whole = t_sent; return Rep(None, "ok", True, None, n, cnt, err)
            if status in ("over", "full") and self.on:
                self.mode = "tiles"; self.tiles = self._split(self.root); self.rr = 0
                self._log(f"{self.cmd}: the whole-map query is {'too big for the game (over 16384 results)' if status == 'over' else 'cut at its row cap (%s)' % self.cap}"
                          f" -> 4 tiles of {self.radius(self.tiles[0]):.0f} m (quadtree, split on overflow)")
                self._inc("tiled")
            return Rep(None, status, False, None, n, cnt, err)
        if not any(t is tile for t in self.tiles): return Rep(None, "mixed", False, None, n, cnt, err)   # a tile split since the request
        if status == "ok":
            tile["t_ok"] = t_sent; tile["cut"] = False; tile["blind"] = False; return Rep(tile, "ok", False, tile, n, cnt, err)
        if status in ("over", "full"):
            if tile["h"] / 2.0 >= MIN_H and len(self.tiles) + 3 <= MAX_TILES:
                kids = self._split(tile); self.tiles = [t for t in self.tiles if t is not tile] + kids
                for k, hid in list(self.home.items()):   # the split tile's rows go to the child that holds their last position
                    if hid != tile["id"]: continue
                    q = self.rpos.get(k); c = next((t for t in kids if q is not None and self.inside(t, q[0], q[1])), None)
                    if c is not None: self.home[k] = c["id"]
                    else: self.home.pop(k, None)
                if self.n_log < 40:
                    self.n_log += 1; self._log(f"{self.cmd} tile ({tile['x']:.0f},{tile['z']:.0f}) r {self.radius(tile):.0f} {status} (n={n} count={cnt}) -> 4 tiles of {self.radius(kids[0]):.0f} m, {len(self.tiles)} tiles")
                self._inc("split")
                return Rep(None, status, False, None, n, cnt, err)   # second review: its rows get no home in the dead tile (a child that lists them homes them)
            else:
                key = (round(tile["x"]), round(tile["z"]))
                if status == "full": tile["t_ok"] = t_sent; tile["cut"] = True   # cut, yet the smallest tile: its rows are what the game gives (nothing dropped, no pick-up verdict)
                else:   # second review: a blind tile lists nothing - no fresh verdict from it, its rows lose their home (row_max or another tile decides)
                    tile["blind"] = True
                    for k in [k for k, hid in self.home.items() if hid == tile["id"]]: self.home.pop(k, None)
                if key not in self.blind:
                    self.blind.add(key)
                    self._log(f"{self.cmd} tile ({tile['x']:.0f},{tile['z']:.0f}) r {self.radius(tile):.0f} still {status} at the smallest size / tile cap ({len(self.tiles)} tiles)"
                              + (" - this spot stays blind" if status == "over" else " - rows past the cap are missed"))
                    self._inc("blind")
        return Rep(tile, status, False, None, n, cnt, err)

    def merge(self, old, new, rep, now, pos, moving=None):
        """-> a NEW table: old (key -> row) merged with this reply's rows (key -> row). pos(row) -> (x, z); moving(row) -> True for a
        crewed / moving row (kept until row_max when its home tile no longer lists it)"""
        if rep.replace:
            self.seen = {k: now for k in new}; self.home = {}; self.rpos = {}
            for k, r in new.items():
                try: self.rpos[k] = pos(r)
                except Exception: pass
            return dict(new)
        out = dict(old); tid = rep.tile["id"] if rep.tile is not None else None
        for k, r in new.items():
            out[k] = r; self.seen[k] = now
            try: self.rpos[k] = pos(r)
            except Exception: pass
            if tid is not None: self.home[k] = tid
        t = rep.drop_tile
        if t is not None:
            for k in [k for k in out if k not in new and self.home.get(k) == t["id"]]:
                if moving is not None:
                    try: mv = moving(out[k])
                    except Exception: mv = False
                    if mv: continue   # it may have crossed into another tile: row_max decides
                out.pop(k, None); self.seen.pop(k, None); self.home.pop(k, None); self.rpos.pop(k, None)
        rm = self.row_max()
        for k in [k for k in out if now - self.seen.setdefault(k, now) > rm]:
            out.pop(k, None); self.seen.pop(k, None); self.home.pop(k, None); self.rpos.pop(k, None)
        return out

    def summary(self):
        if self.mode == "whole": return f"{self.cmd} whole-map circle, replies {self.n_rep} over {self.n_over} full {self.n_full} fail {self.n_fail} lost {self.n_lost} orphans {self.n_orphan}"
        ds = [t.get("d", 0) for t in self.tiles] or [0]
        return (f"{self.cmd} {len(self.tiles)} tiles (r {min(self.radius(t) for t in self.tiles):.0f}..{max(self.radius(t) for t in self.tiles):.0f} m, depth {min(ds)}..{max(ds)},"
                f" cycle {self.cycle_s():.1f} s), replies {self.n_rep} over {self.n_over} full {self.n_full} fail {self.n_fail} lost {self.n_lost} orphans {self.n_orphan}"
                f" wide {self.n_wide} blind {len(self.blind)}")
