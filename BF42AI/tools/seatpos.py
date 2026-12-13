"""s8t353 SEAT POSITION patch (rule and facts at tools/vehcrew.nested_pcos): adds 'pco_pos' (the seat PCO's position in the vehicle frame) to every seat of
an existing vehicles_<mod>.json / vehicles_level.json without rebuilding it - nothing else in the file changes (checked: the file is re-written only when
its unchanged re-dump is byte-identical to it). A vehicle whose seat list does not match the template tree (pco names in order) is left as it is.
s8t354: also sets every landing craft's (vtype VTLcvp) 'ramp' (vehcrew.has_ramp).
usage: python seatpos.py <Objects dir> <vehicles json> [--dry]"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vehcrew

def patch(objdir, jpath, dry=False):
    T, _AI = vehcrew.parse(objdir)
    raw = open(jpath, "rb").read().decode("utf-8"); J = json.loads(raw)
    crlf = "\r\n" in raw; norm = raw.replace("\r\n", "\n"); tail = "\n" if norm.endswith("\n") else ""   # modgen writes in text mode (CRLF on Windows)
    same_fmt = json.dumps(J, indent=1, sort_keys=True) + tail == norm
    V = J.get("vehicles") if isinstance(J.get("vehicles"), dict) else J
    st = dict(vehicles=0, patched=0, mismatch=0, moved_seats=0, moved_entries=0, craft=0, ramp=[], noramp=[], changed=[])
    for key, v in V.items():
        if not isinstance(v, dict) or not v.get("seats") or key not in T or T[key]["type"].lower() != "playercontrolobject": continue
        st["vehicles"] += 1
        if v.get("vtype") == "VTLcvp":   # s8t354: landing craft 'ramp' (vehcrew.has_ramp) - the side jump out of a full boat is for craft without one
            v["ramp"] = vehcrew.has_ramp(T, key); st["craft"] += 1; st["ramp" if v["ramp"] else "noramp"].append(key)
        so_ = vehcrew.seat_order(T, key)
        if [T[s_]["name"] for s_, _ in so_] != [x.get("pco") for x in v["seats"]]: st["mismatch"] += 1; continue
        mv_ = 0
        for x, (_s, sp) in zip(v["seats"], so_):
            if x.get("pco_pos") != sp: x["pco_pos"] = sp
            if any(abs(c) > 0.05 for c in sp) and x.get("entries"): mv_ += 1; st["moved_entries"] += len(x["entries"])
        st["patched"] += 1
        if mv_: st["moved_seats"] += mv_; st["changed"].append(f"{key} ({v.get('category')}, {mv_} seat{'s' if mv_ > 1 else ''})")
    if not dry and same_fmt:
        out = json.dumps(J, indent=1, sort_keys=True) + tail
        tmp = jpath + ".tmp353"; open(tmp, "wb").write((out.replace("\n", "\r\n") if crlf else out).encode("utf-8")); os.replace(tmp, jpath)
    st["written"] = (not dry) and same_fmt; st["same_fmt"] = same_fmt
    return st

if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    r = patch(a[0], a[1], "--dry" in sys.argv)
    ch = r.pop("changed"); rp_, nr_ = r.pop("ramp"), r.pop("noramp")
    print(json.dumps(r)); print("landing craft with a ramp:", " ".join(rp_)); print("landing craft without:", " ".join(nr_)); print("vehicles with seat entries away from the root:", len(ch)); print("  " + "\n  ".join(ch[:400]))
