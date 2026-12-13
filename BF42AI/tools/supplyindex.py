"""v53x offline: Maps/supply_templates.json = for every object template whose subtree holds a SupplyDepot: [[ox, oy, oz, kind, radius, team, depot]]
(offsets summed along addTemplate / setPosition, kinds as tools/supplymap.py). The brain's runtime builder (brainlib/supplyauto.py) uses it for
maps that carry no supply_points yet, so it needs no game object dump on the user's PC; a map's own ObjectTemplate files are parsed on top.
usage: python3 supplyindex.py <Objects dir> <out json>"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vehcrew
from supplymap_core import kinds, flat
T, _ = vehcrew.parse(sys.argv[1]); out = {}
for name in T:
    acc = flat(T, name)
    if acc: out[name] = acc
json.dump(out, open(sys.argv[2], 'w'))
print(len(out), 'templates with supply depots')
