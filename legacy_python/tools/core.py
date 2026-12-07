"""The planner's tools. Plain Python, no LLM. Each public method of `Session` is one tool.

Tools read only the public side of the world (zone attributes, scan history, conditions)
and whatever the intake step extracted from the feed. They never read hidden leaks or the
true closure list.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from sim.world import World

MEAN_BASE = 0.605          # average detection base rate over leak sizes
ACTIVE_TYPES = {"water_on_surface", "low_pressure", "damp_soil_no_source"}


@dataclass
class Memory:
    """What the planner carries from one day to the next."""
    closures: list = field(default_factory=list)     # dicts: zones, start, end, source
    deferred: list = field(default_factory=list)     # must-dos that did not fit yesterday
    incidents: list = field(default_factory=list)    # repair reports seen so far

    def closed_tonight(self, day: int) -> dict:
        out = {}
        for c in self.closures:
            if c["start"] <= day <= c["end"]:
                for z in c["zones"]:
                    out[z] = c["source"]
        return out


class Session:
    """One planning day."""

    def __init__(self, world: World, day: int, feed: dict, signals: list, memory: Memory,
                 n_cars: int | None = None, use_matching: bool = True, use_text: bool = True):
        self.w, self.day, self.feed, self.mem = world, day, feed, memory
        self.cfg = world.cfg
        self.n_cars = n_cars or self.cfg["fleet"]["n_cars"]
        self.hours = self.cfg["fleet"]["night_hours"]
        self.use_matching = use_matching
        self.signals = signals if use_text else []
        self.must_do, self.plan, self.calls = [], None, []
        for s in self.signals:                       # remember closures and repair reports
            c = s.get("closure")
            if c and c.get("zones"):
                memory.closures.append(dict(zones=c["zones"], start=c["start"], end=c["end"],
                                            source=s["item_id"]))
            if s.get("signal_type") == "corrosion_nearby" or s.get("kind") == "repair_report":
                memory.incidents.append(dict(day=day, zones=s.get("zones", []), text=s.get("summary", ""),
                                             source=s["item_id"]))
        self.closed = memory.closed_tonight(day)

    # ------------------------------------------------------------------ feed
    def get_daily_feed(self) -> dict:
        """Today's digest: alarms, extracted signals, last night's results, closures, fleet."""
        alarms = [dict(item_id=i["item_id"], zone=i["zone"], severity=i["severity"])
                  for i in self.feed["items"] if i["kind"] == "alarm"]
        return dict(
            day=self.day, weather=self.feed["weather"],
            fleet=dict(cars=self.n_cars, night_hours=self.hours),
            alarms=alarms,
            signals=[{k: v for k, v in s.items() if k != "kind"} for s in self.signals],
            scan_results_last_night=self.feed["scan_results"],
            rescans_pending=self.feed["rescans_pending"],
            closed_tonight=[dict(zone=z, source=src) for z, src in sorted(self.closed.items())],
            deferred_from_yesterday=self.mem.deferred,
        )

    # ------------------------------------------------------------------ scoring
    def _table(self) -> pd.DataFrame:
        w, z = self.w, self.w.zones
        d = np.maximum(w.days_since_scan(self.day), 1)
        p = 1 - (1 - z.h_est.values) ** d
        fac = self.cfg["planner"]["signal_factors"]
        mult, why = np.ones(w.n), [[] for _ in range(w.n)]
        seen = set()
        for s in self.signals:
            t = s.get("signal_type")
            if t not in fac or s.get("duplicate_of"):
                continue
            conf = float(s.get("location_confidence", 1.0))
            for zid in s.get("zones", []):
                i = w.zindex.get(zid)
                if i is None or (i, t) in seen:
                    continue
                seen.add((i, t))
                f = fac[t]
                mult[i] *= (1 + (f - 1) * conf) if f > 1 else f ** conf
                why[i].append(f"{t} ({s['item_id']})")
        odds = p / (1 - p) * mult
        p_leak = odds / (1 + odds)
        rows = []
        for i in range(w.n):
            f = w.p_detect_factors(self.day, i)
            mode = f["mode"] if f["mismatch"] is not None else 0.6   # rebuilding a baseline has future value
            comp = f["comparability"] if self.use_matching else 1.0
            pdet = MEAN_BASE * f["ground"] * mode * comp
            hrs = w.scan_hours(i, "passive")
            rows.append(dict(zone=w.zid[i], p_leak=p_leak[i], days_since_scan=int(d[i]),
                             p_detect_tonight=pdet, scan_hours=hrs,
                             comparability=f["comparability"], has_baseline=f["mismatch"] is not None,
                             overdue=bool(d[i] > self.cfg["planner"]["cadence_days"]),
                             signals="; ".join(why[i])))
        t = pd.DataFrame(rows)
        t["value"] = t.p_leak * t.p_detect_tonight / t.scan_hours
        t.loc[t.overdue, "value"] *= 1.15
        t.loc[(t.days_since_scan >= 18) & t.has_baseline, "value"] *= 1.2   # baseline about to expire
        return t

    def score_zones(self, top_k: int = 40) -> list[dict]:
        """Ranked zones with p_leak, p_detect_tonight, value per vehicle-hour and the reasons."""
        t = self._table().sort_values("value", ascending=False).head(top_k)
        z = self.w.zones.set_index("zone_id")
        out = []
        for r in t.itertuples():
            out.append(dict(zone=r.zone, neighbourhood=z.neighbourhood[r.zone],
                            p_leak=round(r.p_leak, 3), p_detect_tonight=round(r.p_detect_tonight, 3),
                            value=round(r.value, 4), days_since_scan=r.days_since_scan,
                            overdue=r.overdue, closed=r.zone in self.closed, signals=r.signals))
        return out

    def check_suitability(self, zone_ids: list[str]) -> list[dict]:
        """Is a scan reliable in these zones tonight?"""
        out = []
        for zid in zone_ids:
            i = self.w.zindex.get(zid)
            if i is None:
                out.append(dict(zone=zid, error="unknown zone"))
                continue
            f = self.w.p_detect_factors(self.day, i)
            score = f["ground"] * f["comparability"] * (0.6 if f["irrigated_today"] else 1.0)
            verdict = "good" if score >= 0.8 else "marginal" if score >= 0.5 else "poor"
            out.append(dict(zone=zid, ground=self.w.zones.ground.iloc[i],
                            comparability=round(f["comparability"], 2),
                            has_stored_pass=f["mismatch"] is not None,
                            irrigated_today=bool(f["irrigated_today"]), verdict=verdict))
        return out

    # ------------------------------------------------------------------ incidents
    def search_incidents(self, query: str, k: int = 5) -> list[dict]:
        """Zone history and any repair reports mentioning this zone or matching the words."""
        w, z = self.w, self.w.zones
        out = []
        i = w.zindex.get(query.strip().upper())
        if i is not None:
            r = z.iloc[i]
            out.append(dict(zone=r.zone_id, summary=(
                f"{r.landmark}, {r.neighbourhood}: {r.material}, about {r.median_age_years:.0f} years old, "
                f"{r.ground} ground, {int(r.leaks_last_5y)} leaks in the last five years, "
                f"{'irrigated landscaping' if r.irrigated else 'no irrigation'}.")))
            out += [m for m in self.mem.incidents if r.zone_id in m["zones"]][-k:]
        else:
            words = {x for x in query.lower().split() if len(x) > 3}
            hits = [m for m in self.mem.incidents if words & set(m["text"].lower().split())]
            out += hits[-k:]
        return out or [dict(note="nothing found")]

    # ------------------------------------------------------------------ routing
    def plan_routes(self, must_do: list[dict] | None = None, force_include: list[dict] | None = None,
                    exclude: list[dict] | None = None, n_cars: int | None = None,
                    hours: float | None = None, only_forced: bool = False) -> dict:
        """Build routes. must_do / force_include / exclude are lists of {zone, reason, sources}."""
        w, cfg = self.w, self.cfg
        n_cars, hours = int(n_cars or self.n_cars), float(hours or self.hours)
        must_do, force_include, exclude = must_do or [], force_include or [], exclude or []
        self.must_do = must_do
        excl = {e["zone"] for e in exclude} | set(self.closed)
        depot = (cfg["city"]["depot_row"], cfg["city"]["depot_col"])
        pos = lambda zid: (int(w.zones.row.iloc[w.zindex[zid]]), int(w.zones.col.iloc[w.zindex[zid]]))
        cars = [dict(stops=[]) for _ in range(n_cars)]
        table = self._table().set_index("zone")

        def route_hours(stops):
            pts = [depot] + [s["_pos"] for s in stops] + [depot]
            return sum(w.travel_hours(a, b) for a, b in zip(pts, pts[1:])) + sum(s["_dur"] for s in stops)

        def best_insertion(stop):
            best = None
            for ci, car in enumerate(cars):
                base = route_hours(car["stops"])
                for j in range(len(car["stops"]) + 1):
                    trial = car["stops"][:j] + [stop] + car["stops"][j:]
                    h = route_hours(trial)
                    if h <= hours + 1e-9 and (best is None or h - base < best[0]):
                        best = (h - base, ci, j)
            return best

        deferred, used = [], set()
        for m in must_do:                                   # must-dos first
            zid = m.get("zone")
            if zid not in w.zindex:
                deferred.append(dict(zone=zid, reason="unknown zone", sources=m.get("sources", [])))
                continue
            if zid in self.closed:
                deferred.append(dict(zone=zid, reason=f"closed tonight ({self.closed[zid]})",
                                     sources=m.get("sources", []) + [self.closed[zid]]))
                continue
            if zid in excl:
                why = next((e.get("reason", "") for e in exclude if e["zone"] == zid), "excluded")
                deferred.append(dict(zone=zid, reason=f"excluded: {why}", sources=m.get("sources", [])))
                continue
            if zid in used:
                continue
            mode = m.get("mode", "active")
            stop = dict(zone=zid, mode=mode, reason=m.get("reason", ""), sources=m.get("sources", []),
                        must_do=True, _pos=pos(zid), _dur=w.scan_hours(w.zindex[zid], mode),
                        _gain=0.5 if mode == "active" else float(table.p_leak[zid] * table.p_detect_tonight[zid]))
            b = best_insertion(stop)
            if b is None:
                deferred.append(dict(zone=zid, reason="no capacity left tonight", sources=m.get("sources", [])))
            else:
                cars[b[1]]["stops"].insert(b[2], stop)
                used.add(zid)

        forced = {f["zone"]: f for f in force_include if f.get("zone") in w.zindex}
        cand = table[~table.index.isin(excl | used)].sort_values("value", ascending=False)
        cand = cand.head(0 if only_forced else cfg["planner"]["candidates_considered"])
        pool = {}
        for zid in list(forced) + list(cand.index):
            if zid in excl or zid in used or zid in pool:
                continue
            f = forced.get(zid)
            gain = float(table.p_leak[zid] * table.p_detect_tonight[zid])
            if f is not None and "weight" in f:
                gain = float(f["weight"])
            pool[zid] = dict(zone=zid, mode="passive", must_do=False, _pos=pos(zid),
                             _dur=float(table.scan_hours[zid]), _gain=gain, _forced=f is not None,
                             reason=(f.get("reason", "forced by planner") if f else
                                     (table.signals[zid] or
                                      f"risk {table.p_leak[zid]:.2f}, {int(table.days_since_scan[zid])} days since last scan")),
                             sources=(f.get("sources", []) if f else []))
        while pool:                                          # greedy: best expected leaks per added hour
            best = None
            for zid, stop in pool.items():
                b = best_insertion(stop)
                if b is None:
                    continue
                ratio = (0 if only_forced or not stop["_forced"] else 1e6) + stop["_gain"] / max(b[0], 1e-6)
                if best is None or ratio > best[0]:
                    best = (ratio, zid, b)
            if best is None:
                break
            _, zid, b = best
            cars[b[1]]["stops"].insert(b[2], pool.pop(zid))
        not_fitted = [zid for zid, s in pool.items() if s["_forced"]]
        for car in cars:                                     # 2-opt: untangle each route
            st, improved = car["stops"], True
            while improved and len(st) > 2:
                improved = False
                for i in range(len(st) - 1):
                    for j in range(i + 1, len(st)):
                        trial = st[:i] + st[i:j + 1][::-1] + st[j + 1:]
                        if route_hours(trial) < route_hours(st) - 1e-9:
                            st, improved = trial, True
            car["stops"] = st

        out_cars, exp = [], 0.0
        for ci, car in enumerate(cars):
            t, prev, stops = 22.0, depot, []
            for s in car["stops"]:
                t += w.travel_hours(prev, s["_pos"])
                stops.append(dict(zone=s["zone"], mode=s["mode"], eta=f"{int(t) % 24:02d}:{int(t % 1 * 60):02d}",
                                  must_do=s["must_do"], reason=s["reason"], sources=s["sources"]))
                t += s["_dur"]
                prev = s["_pos"]
                exp += s["_gain"]
            hrs = route_hours(car["stops"])
            km = sum(w.zones.pipe_km.iloc[w.zindex[s["zone"]]] if s["mode"] == "passive" else 5.0
                     for s in car["stops"])
            out_cars.append(dict(car=ci + 1, hours=round(hrs, 2), scan_km=round(float(km)), stops=stops))
        self.plan = dict(day=self.day, cars=out_cars, deferred=deferred,
                         excluded=[dict(zone=e["zone"], reason=e.get("reason", "")) for e in exclude],
                         forced_not_fitted=not_fitted, expected_leaks_found=round(exp, 2), warnings=[])
        return self.plan

    # ------------------------------------------------------------------ validation
    def validate_plan(self, plan: dict | None = None) -> dict:
        """Rule checks. Returns {ok, violations}."""
        plan = plan or self.plan
        v = []
        if not plan:
            return dict(ok=False, violations=["no plan has been built"])
        seen = set()
        for car in plan.get("cars", []):
            if car.get("hours", 0) > self.hours + 0.01:
                v.append(f"car {car['car']} exceeds the night window ({car['hours']} h)")
            for s in car.get("stops", []):
                zid = s.get("zone")
                if zid not in self.w.zindex:
                    v.append(f"unknown zone {zid}")
                if zid in seen:
                    v.append(f"zone {zid} appears twice")
                seen.add(zid)
                if zid in self.closed:
                    v.append(f"zone {zid} is closed tonight ({self.closed[zid]})")
                if not s.get("reason"):
                    v.append(f"stop {zid} has no reason")
        handled = seen | {d["zone"] for d in plan.get("deferred", [])}
        for m in self.must_do:
            if m.get("zone") not in handled:
                v.append(f"must-do {m.get('zone')} is neither planned nor deferred")
        for d in plan.get("deferred", []):
            if not d.get("reason"):
                v.append(f"deferred {d.get('zone')} has no reason")
        for e in plan.get("excluded", []):
            if not e.get("reason"):
                v.append(f"excluded {e.get('zone')} has no reason")
        return dict(ok=not v, violations=v)

    # ------------------------------------------------------------------ explain / log
    def explain_stop(self, zone: str) -> dict:
        """Score breakdown and source items for one zone."""
        zid = zone.strip().upper()
        if zid not in self.w.zindex:
            return dict(error=f"unknown zone {zone}")
        t = self._table().set_index("zone").loc[zid]
        r = self.w.zones.iloc[self.w.zindex[zid]]
        in_plan = next((dict(car=c["car"], **s) for c in (self.plan or {}).get("cars", [])
                        for s in c["stops"] if s["zone"] == zid), None)
        return dict(zone=zid, landmark=r.landmark, neighbourhood=r.neighbourhood,
                    material=r.material, age_years=float(r.median_age_years), ground=r.ground,
                    leaks_last_5y=int(r.leaks_last_5y), days_since_scan=int(t.days_since_scan),
                    p_leak=round(float(t.p_leak), 3), p_detect_tonight=round(float(t.p_detect_tonight), 3),
                    comparability=round(float(t.comparability), 2), value=round(float(t.value), 4),
                    signals=t.signals, closed_tonight=zid in self.closed, in_plan=in_plan)

    def log_decision(self, brief: str, path: str | Path | None = None) -> dict:
        """Append the plan and its brief to the decision log."""
        rec = dict(day=self.day, plan=self.plan, brief=brief)
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.mem.deferred = [d for d in (self.plan or {}).get("deferred", [])
                             if "capacity" in d.get("reason", "")]
        return dict(logged=True)
