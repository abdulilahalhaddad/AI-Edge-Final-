# Map data sources

- `nodes.csv`, `edges.csv`: Atlanta drivable street network (13,211 intersections, 18,301 street
  segments, about 2,820 km), copied from the public repository
  github.com/GargAniket/Atlanta-Street-Network-Search. The column layout (osmid, u, v, length)
  is that of an OSMnx export of OpenStreetMap data. The repository states no licence.
  OpenStreetMap data is © OpenStreetMap contributors, ODbL. Before publishing this project,
  re-export the network directly from OpenStreetMap so the licence trail is clean.
- `atlanta.geojson`: neighbourhood outlines from github.com/blackmad/neighborhoods (crowd-sourced,
  2013). Used only to give zones a neighbourhood name.

The network has no street names and no road classes. "Busy corridors" are estimated from the
network's shape (how many shortest paths use a segment), not from measured traffic.
