"""Turns the raw Atlanta street network into web/atlanta.js for the page.

    python web/prep_atlanta.py
"""
import csv, heapq, json, math, random, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "data_src"
CELL_KM, MIN_KM, BUSY_SHARE = 1.6, 3.0, 0.12

nodes = [(r["osmid"], float(r["y"]), float(r["x"])) for r in csv.DictReader(open(SRC / "nodes.csv"))]
idx = {n[0]: i for i, n in enumerate(nodes)}
lat0, lon0 = min(n[1] for n in nodes), min(n[2] for n in nodes)
KX, KY = 111.32 * math.cos(math.radians(33.75)), 110.57
X = [round((n[2] - lon0) * KX, 4) for n in nodes]
Y = [round((n[1] - lat0) * KY, 4) for n in nodes]

arcs = {}
for r in csv.DictReader(open(SRC / "edges.csv")):
    u, v = idx[r["u"]], idx[r["v"]]
    if u != v:
        arcs[(u, v)] = min(float(r["length"]), arcs.get((u, v), 1e9))
edges = {}                                   # undirected: (a, b) -> [len_m, oneway(0 none, 1 a->b, 2 b->a)]
for (u, v), l in arcs.items():
    a, b = min(u, v), max(u, v)
    both = (v, u) in arcs
    edges[(a, b)] = [l, 0 if both else (1 if u == a else 2)]
E = [(a, b, l, ow) for (a, b), (l, ow) in sorted(edges.items())]

# Busy corridors: share of sampled shortest paths that use each segment (a proxy for through traffic).
adj = [[] for _ in nodes]
for (u, v), l in arcs.items():
    adj[u].append((v, l))
eid = {(a, b): i for i, (a, b, _, _) in enumerate(E)}
use = [0.0] * len(E)
rnd = random.Random(7)
for s in rnd.sample(range(len(nodes)), 220):
    dist, prev, order = {s: 0.0}, {}, []
    pq = [(0.0, s)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u]:
            continue
        order.append(u)
        for v, l in adj[u]:
            nd = d + l
            if nd < dist.get(v, 1e18):
                dist[v], prev[v] = nd, u
                heapq.heappush(pq, (nd, v))
    load = {u: 1.0 for u in order}
    for u in reversed(order):
        p = prev.get(u)
        if p is not None:
            load[p] += load[u]
            use[eid[(min(u, p), max(u, p))]] += load[u]
cut = sorted(use)[int((1 - BUSY_SHARE) * len(use))]
busy = [1 if x >= cut else 0 for x in use]

# Neighbourhood names by point-in-polygon, nearest centroid otherwise.
polys = []
for f in json.load(open(SRC / "atlanta.geojson"))["features"]:
    g = f["geometry"]
    rings = [p[0] for p in g["coordinates"]] if g["type"] == "MultiPolygon" else [g["coordinates"][0]]
    for ring in rings:
        pts = [((x - lon0) * KX, (y - lat0) * KY) for x, y in ring]
        polys.append((f["properties"]["name"], pts, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)))

def inside(px, py, pts):
    c = False
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            c = not c
    return c

def hood(px, py):
    for name, pts, _, _ in polys:
        if inside(px, py, pts):
            return name
    return min(polys, key=lambda p: (p[2] - px) ** 2 + (p[3] - py) ** 2)[0]

# Largest strongly connected part of the network: a car that stays inside it can always get home.
sys.setrecursionlimit(10000)
radj = [[] for _ in nodes]
for (u, v) in arcs:
    radj[v].append(u)
def reach(start, graph):
    seen, stack = {start}, [start]
    while stack:
        u = stack.pop()
        for v in graph[u]:
            v = v[0] if isinstance(v, tuple) else v
            if v not in seen:
                seen.add(v); stack.append(v)
    return seen
best = set()
for s0 in rnd.sample(range(len(nodes)), 12):
    comp = reach(s0, adj) & reach(s0, radj)
    if len(comp) > len(best):
        best = comp
ok = [1 if i in best else 0 for i in range(len(nodes))]

cells = {}
for i, (a, b, l, ow) in enumerate(E):
    if not (ok[a] and ok[b]):
        continue
    mx, my = (X[a] + X[b]) / 2, (Y[a] + Y[b]) / 2
    cells.setdefault((int(my // CELL_KM), int(mx // CELL_KM)), []).append(i)
zones, ezone = [], [-1] * len(E)
for (r, c), es in sorted(cells.items()):
    km = sum(E[i][2] for i in es) / 1000
    if km < MIN_KM:
        continue
    cx, cy = (c + 0.5) * CELL_KM, (r + 0.5) * CELL_KM
    arc_km = sum(E[i][2] * (2 if E[i][3] == 0 else 1) for i in es) / 1000
    zones.append(dict(row=r, col=c, nb=hood(cx, cy), street_km=round(km, 2), arc_km=round(arc_km, 2),
                      busy_share=round(sum(E[i][2] for i in es if busy[i]) / 1000 / km, 3)))
    for i in es:
        ezone[i] = len(zones) - 1

out = dict(lat0=lat0, lon0=lon0, kx=KX, ky=KY, cell=CELL_KM, x=X, y=Y,
           ea=[e[0] for e in E], eb=[e[1] for e in E], el=[round(e[2]) for e in E],
           ef=[e[3] | (busy[i] << 2) for i, e in enumerate(E)], ez=ezone, ok=ok, zones=zones,
           hoods=[dict(name=n, x=round(cx, 2), y=round(cy, 2)) for n, _, cx, cy in polys])
(HERE / "atlanta.js").write_text("const ATL = " + json.dumps(out, separators=(",", ":")) + ";\nif (typeof module !== \"undefined\") module.exports = ATL;\n")
print(f"connected core: {sum(ok)} of {len(nodes)} nodes")
print(f"{len(nodes)} nodes, {len(E)} segments, {sum(e[2] for e in E) / 1000:.0f} km, {len(zones)} zones, "
      f"{sum(1 for z in ezone if z < 0)} segments outside zones, busy km {sum(E[i][2] for i in range(len(E)) if busy[i]) / 1000:.0f}, "
      f"file {(HERE / 'atlanta.js').stat().st_size / 1e6:.2f} MB")
print("extent km", max(X), max(Y), "| zone street km: min/median/max",
      sorted(z["street_km"] for z in zones)[0], sorted(z["street_km"] for z in zones)[len(zones) // 2], sorted(z["street_km"] for z in zones)[-1],
      "| arc km total", round(sum(z["arc_km"] for z in zones)), "| busy zones", sum(z["busy_share"] >= 0.25 for z in zones))
print(sorted({z["nb"] for z in zones})[:30])
