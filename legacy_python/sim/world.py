"""The simulated world: city, hidden leaks, weather, closures and the radar outcome model.

Nothing in here is visible to the agents except through `World.public_*` methods and the
daily feed. `truth` attributes (leaks, closures, h_true) are for the simulator and the
evaluation only.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

NEIGHBOURHOODS = [
    "Al Khumrah", "Petromin", "Al Mahjar",
    "Al Balad", "Al Sabeel", "Al Jamiah",
    "Al Hamra", "Al Aziziyah", "Al Faisaliyah",
    "Al Shati", "Al Rawdah", "Al Safa",
    "Obhur", "Al Naeem", "Al Marwah",
]
LM_TYPES = ["Mosque", "Park", "School", "Clinic", "Market", "Roundabout",
            "Petrol Station", "Mall", "Pharmacy", "Bakery"]
LM_TYPES_AR = ["مسجد", "حديقة", "مدرسة", "مستوصف", "سوق", "دوار",
               "محطة وقود", "مجمع", "صيدلية", "مخبز"]
LM_NAMES = ["Al Noor", "Al Salam", "Al Huda", "Al Amal", "Al Fajr", "Al Rahma", "Al Iman",
            "Al Waha", "Al Nakheel", "Al Bahr", "Al Andalus", "Al Yasmin", "Al Manar",
            "Al Riyadh", "Al Madinah", "Al Zahra", "Al Wurud", "Al Basateen", "Al Muruj",
            "Al Nahda", "Al Wafa", "Al Khair", "Al Taqwa", "Al Furqan", "Al Bayan",
            "Al Safwa", "Al Rayyan", "Al Jawhara", "Al Qimma", "Al Sahil"]
LM_NAMES_AR = ["النور", "السلام", "الهدى", "الأمل", "الفجر", "الرحمة", "الإيمان",
               "الواحة", "النخيل", "البحر", "الأندلس", "الياسمين", "المنار",
               "الرياض", "المدينة", "الزهراء", "الورود", "البساتين", "المروج",
               "النهضة", "الوفاء", "الخير", "التقوى", "الفرقان", "البيان",
               "الصفوة", "الريان", "الجوهرة", "القمة", "الساحل"]
SIZES = ["small", "medium", "large"]


def load_config(path: str | Path | None = None) -> dict:
    if path is None and (ROOT / "config.json").exists():      # the web build ships JSON
        import json
        return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    import yaml
    with open(path or ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _u(*keys: int) -> float:
    """A uniform random number that depends only on its keys (same luck for every policy)."""
    return float(np.random.default_rng([abs(int(k)) for k in keys]).random())


def make_zones(cfg: dict, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng([seed, 1])
    R, C = cfg["city"]["rows"], cfg["city"]["cols"]
    km = cfg["city"]["zone_km"]
    lm_order = rng.permutation(len(LM_TYPES) * len(LM_NAMES))
    rows = []
    for r in range(R):
        for c in range(C):
            i = r * C + c
            age = float(np.clip(45 - 1.3 * abs(r - 5) - 1.0 * c + rng.normal(0, 6), 2, 55))
            if age > 35:
                mat = rng.choice(["asbestos cement", "ductile iron"])
            elif age > 15:
                mat = rng.choice(["ductile iron", "PVC"], p=[0.6, 0.4])
            else:
                mat = rng.choice(["HDPE", "PVC"], p=[0.6, 0.4])
            ground = "saline" if c < 2 else ("clay" if rng.random() < 0.2 else "sand")
            k = int(lm_order[i])
            t, n = k % len(LM_TYPES), k // len(LM_TYPES)
            rows.append(dict(
                zone_id=f"Z{i + 1:03d}", idx=i, row=r, col=c,
                neighbourhood=NEIGHBOURHOODS[(r // 5) * 3 + min(c // 4, 2)],
                landmark=f"{LM_NAMES[n]} {LM_TYPES[t]}",
                landmark_ar=f"{LM_TYPES_AR[t]} {LM_NAMES_AR[n]}",
                lat=cfg["city"]["origin_lat"] + (r + 0.5) * km / 111.0,
                lon=cfg["city"]["origin_lon"] + (c + 0.5) * km / 103.5,
                pipe_km=round(float(rng.uniform(20, 50)), 1),
                material=str(mat), median_age_years=round(age, 1),
                depth_m=round(float(rng.uniform(0.6, 3.0)), 1), ground=ground,
                pressure_band=str(rng.choice(["low", "normal", "high"], p=[0.2, 0.6, 0.2])),
                irrigated=bool(rng.random() < cfg["world_events"]["irrigated_share"]),
                _cond=float(rng.normal(0, 0.5)),
                _deteriorating=bool(rng.random() < cfg["leaks"]["deteriorating_share"]),
            ))
    z = pd.DataFrame(rows)
    mat_eff = {"asbestos cement": 0.5, "ductile iron": 0.2, "PVC": 0.0, "HDPE": -0.4}
    pr_eff = {"low": -0.2, "normal": 0.0, "high": 0.4}
    logit = (0.035 * (z.median_age_years - 25) + z.material.map(mat_eff)
             + z.pressure_band.map(pr_eff) + z._cond)
    base = np.exp(logit)
    base = base / base.sum() * cfg["leaks"]["births_per_night"]
    # History reflects the base hazard for 4.5 of 5 years; recent deterioration barely shows.
    boost = np.where(z._deteriorating, cfg["leaks"]["deteriorating_boost"], 1.0)
    z["leaks_last_5y"] = rng.poisson(base * 1825 * (0.9 + 0.1 * boost))
    h_true = base * boost
    z["_h_true"] = np.clip(h_true / h_true.sum() * cfg["leaks"]["births_per_night"], 0, 0.2)
    z["h_est"] = _fit_hazard(z)
    return z


def _fit_hazard(z: pd.DataFrame) -> np.ndarray:
    """Risk model: Poisson regression on zone attributes (fitted by Newton's method), blended
    with each zone's own five-year leak history."""
    cols = [np.ones(len(z)), (z.median_age_years.values - 25) / 10]
    for col in ("material", "pressure_band"):
        for level in sorted(z[col].unique())[1:]:
            cols.append((z[col] == level).values.astype(float))
    X = np.column_stack(cols)
    y = z.leaks_last_5y.values.astype(float)
    b = np.zeros(X.shape[1])
    b[0] = math.log(y.mean() + 1e-9)
    for _ in range(40):
        mu = np.exp(X @ b)
        b = b + np.linalg.solve(X.T @ (X * mu[:, None]) + 1e-6 * np.eye(len(b)), X.T @ (y - mu))
    mu = np.exp(X @ b)
    return (0.5 * mu + y) / (1.5 * 1825)


class World:
    """One simulated city for one seed. Exogenous events are drawn up front so that every
    policy faces exactly the same leaks, weather, closures and noise."""

    def __init__(self, cfg: dict, seed: int, days: int | None = None):
        self.cfg, self.seed = cfg, seed
        self.days = days or cfg["sim"]["days"]
        self.zones = make_zones(cfg, seed)
        self.n = len(self.zones)
        self.zid = list(self.zones.zone_id)
        self.zindex = {z: i for i, z in enumerate(self.zid)}
        rng = np.random.default_rng([seed, 2])
        self._draw_weather(rng)
        self._draw_leaks(rng)
        self._draw_closures(rng)
        self._draw_noise(rng)
        # Scan state at the start: every zone was last scanned 1-19 days ago.
        self.last_scan = -rng.integers(0, 19, self.n)          # day index of last passive scan
        self.passes = [[(int(self.last_scan[i]), self._random_cond(rng, i))] for i in range(self.n)]
        self.day = 1
        self.pending = {}            # zone index -> list of pending mid-confidence detections
        self.last_results = []       # scan results from the previous night (public)
        self.new_repairs = []        # leaks confirmed last night
        self.log = []                # one record per executed night

    # ---------- exogenous draws ----------
    def _draw_weather(self, rng):
        we = self.cfg["world_events"]
        rain = rng.random(self.days + 40) < we["rain_prob"]
        self.rain_day = {d: bool(rain[d + 39]) for d in range(-39, self.days + 1)}

    def conditions(self, day: int, i: int) -> tuple:
        """(rain in last 3 days, irrigated today, high tide) for zone i on a day."""
        z = self.zones.iloc[i]
        rain_recent = any(self.rain_day.get(d, False) for d in (day, day - 1, day - 2))
        irrig = bool(z.irrigated) and ((day + i) % 3 == 0)
        tide = (z.ground == "saline") and (day % 4 < 2)
        return (rain_recent, irrig, tide)

    def _random_cond(self, rng, i):
        return self.conditions(int(-rng.integers(0, 19)), i)

    def _draw_leaks(self, rng):
        L = self.cfg["leaks"]
        h = self.zones._h_true.values
        leaks = []

        def add(zone_i, start):
            size = str(rng.choice(SIZES, p=[L["size_probs"][s] for s in SIZES]))
            surf = None
            if rng.random() < L["surface_prob"][size]:
                surf = start + 1 + int(rng.geometric(1 / L["surface_delay_mean"][size]))
            hint = None
            if surf is None and rng.random() < L["hint_prob"]:
                hint = start + 2 + int(rng.integers(0, 10))
            leaks.append(dict(
                leak_id=f"L{len(leaks) + 1:04d}", zone=int(zone_i), start=int(start), size=size,
                surf_day=surf, alarm=bool(surf is not None and rng.random() < L["alarm_prob"][size]),
                hint_day=hint, found_day=None, found_by=None))

        for zi in rng.choice(self.n, L["initial_live"], p=h / h.sum()):
            add(zi, -int(rng.integers(1, 25)))
        for d in range(1, self.days + 1):
            for zi in np.nonzero(rng.random(self.n) < h)[0]:
                add(zi, d)
        self.leaks = leaks

    def _draw_closures(self, rng):
        we = self.cfg["world_events"]
        self.closures = []
        for d in range(1, self.days + 1):
            if rng.random() < we["closures_per_day"]:
                z0 = int(rng.integers(0, self.n))
                zs = {z0} | ({z0 + 1} if (z0 + 1) % self.cfg["city"]["cols"] and rng.random() < 0.5 else set())
                start = d + int(rng.integers(0, 2))
                self.closures.append(dict(
                    closure_id=f"N{len(self.closures) + 1:03d}", zones=sorted(zs), notice_day=d,
                    start=start, end=start + int(rng.integers(1, 5)),
                    reason=str(rng.choice(["road resurfacing", "a public event", "sewer works",
                                           "a utility crossing", "bridge maintenance"]))))

    def _draw_noise(self, rng):
        we = self.cfg["world_events"]
        self.noise = {d: dict(false_alarms=[], irrigation=[], chatter=0) for d in range(1, self.days + 1)}
        irrigated = np.nonzero(self.zones.irrigated.values)[0]
        for d in range(1, self.days + 1):
            for _ in range(rng.poisson(we["false_alarms_per_day"])):
                self.noise[d]["false_alarms"].append(int(rng.integers(0, self.n)))
            todays = [int(i) for i in irrigated if (d + i) % 3 == 0]
            for _ in range(rng.poisson(we["irrigation_complaints_per_day"])):
                if todays:
                    self.noise[d]["irrigation"].append(int(rng.choice(todays)))
            self.noise[d]["chatter"] = int(rng.poisson(we["chatter_per_day"]))

    # ---------- truth helpers (simulator and evaluation only) ----------
    def closed_zones(self, day: int) -> set[int]:
        return {z for c in self.closures if c["start"] <= day <= c["end"] for z in c["zones"]}

    def live_leaks(self, day: int, zone: int | None = None):
        return [l for l in self.leaks if l["start"] <= day and l["found_day"] is None
                and (zone is None or l["zone"] == zone)]

    def flagged(self, leak: dict, day: int) -> bool:
        """True if the outside world already points at this leak (complaint, alarm, hint, detection)."""
        return ((leak["surf_day"] is not None and leak["surf_day"] <= day)
                or (leak["hint_day"] is not None and leak["hint_day"] <= day)
                or any(p.get("leak_id") == leak["leak_id"] for p in self.pending.get(leak["zone"], [])))

    # ---------- public view (what tools may read) ----------
    def days_since_scan(self, day: int) -> np.ndarray:
        return day - self.last_scan

    def mismatch(self, day: int, i: int) -> float | None:
        """0 = tonight matches a stored pass, 1 = fully different. None = no usable stored pass."""
        r = self.cfg["radar"]
        stored = [c for (d, c) in self.passes[i] if day - d <= r["baseline_expiry_days"]]
        if not stored:
            return None
        w = r["mismatch_weights"]
        now = self.conditions(day, i)
        ws = (w["rain"], w["irrigation"], w["tide"])
        return min(sum(wk for wk, a, b in zip(ws, now, c) if a != b) for c in stored)

    def p_detect_factors(self, day: int, i: int, use_matching: bool = True) -> dict:
        r = self.cfg["radar"]
        m = self.mismatch(day, i)
        ground = r["ground"][self.zones.ground.iloc[i]]
        if m is None:
            mode, comp = r["passive_first_pass"], 1.0
        else:
            mode = r["passive_with_baseline"]
            comp = 1 - (1 - r["comparability_floor"]) * m
        return dict(ground=ground, mode=mode, comparability=comp, mismatch=m,
                    irrigated_today=self.conditions(day, i)[1])

    def travel_hours(self, a: tuple, b: tuple) -> float:
        km = self.cfg["city"]["zone_km"] * (abs(a[0] - b[0]) + abs(a[1] - b[1]))
        return km / self.cfg["fleet"]["travel_speed_kmh"]

    def scan_hours(self, i: int, mode: str) -> float:
        f = self.cfg["fleet"]
        return f["active_scan_hours"] if mode == "active" else self.zones.pipe_km.iloc[i] / f["scan_speed_kmh"]

    # ---------- executing a night ----------
    def execute(self, plan: dict) -> dict:
        """Run tonight's plan against the hidden truth. Returns the night's record."""
        day, r = self.day, self.cfg["radar"]
        closed = self.closed_zones(day)
        results, found, rec = [], [], dict(day=day, stops=0, scan_km=0.0, wasted_stops=0,
                                           false_tickets=0, rescans_cleared=0, found=0)
        for car in plan.get("cars", []):
            for stop in car.get("stops", []):
                i = self.zindex.get(stop["zone"])
                if i is None:
                    rec["wasted_stops"] += 1
                    continue
                rec["stops"] += 1
                if i in closed:
                    rec["wasted_stops"] += 1
                    results.append(dict(zone=self.zid[i], status="could_not_scan", note="road closed"))
                    continue
                mode = stop.get("mode", "passive")
                f = self.p_detect_factors(day, i)
                if mode == "active":
                    rec["scan_km"] += 5.0
                    for p in self.pending.pop(i, []):          # resolve mid-confidence detections
                        leak = next((l for l in self.leaks if l["leak_id"] == p.get("leak_id")), None)
                        if leak and leak["found_day"] is None and _u(self.seed, day, i, 7) < 0.9:
                            self._find(leak, day, "rescan", found, results)
                        elif not leak:
                            rec["rescans_cleared"] += 1
                            results.append(dict(zone=self.zid[i], status="rescan_cleared"))
                    for leak in self.live_leaks(day, i):
                        if self.flagged(leak, day):
                            p = r["base"][leak["size"]] * f["ground"]
                            if _u(self.seed, day, i, int(leak["leak_id"][1:])) < p:
                                self._find(leak, day, "active", found, results)
                    if _u(self.seed, day, i, 9) < 0.02:
                        rec["false_tickets"] += 1
                        results.append(dict(zone=self.zid[i], status="ticket_false", confidence=0.72))
                else:
                    rec["scan_km"] += float(self.zones.pipe_km.iloc[i])
                    for leak in self.live_leaks(day, i):
                        p = r["base"][leak["size"]] * f["ground"] * f["mode"] * f["comparability"]
                        if _u(self.seed, day, i, int(leak["leak_id"][1:])) < p:
                            conf = float(np.clip(0.55 + 0.4 * _u(self.seed, day, i, int(leak["leak_id"][1:]), 3), 0, 0.99))
                            if conf >= r["ticket_threshold"]:
                                self._find(leak, day, "passive", found, results, conf)
                            else:
                                self.pending.setdefault(i, []).append(dict(leak_id=leak["leak_id"], confidence=conf))
                                results.append(dict(zone=self.zid[i], status="rescan_needed", confidence=round(conf, 2)))
                    lam = r["false_alarm_rate"] * (1 + r["false_alarm_mismatch_mult"] * (f["mismatch"] or 0))
                    if f["irrigated_today"]:
                        lam *= r["false_alarm_irrigation_mult"]
                    if _u(self.seed, day, i, 11) < 1 - math.exp(-lam):
                        conf = float(np.clip(0.3 + 0.55 * _u(self.seed, day, i, 12), 0, 0.99))
                        if conf >= r["ticket_threshold"]:
                            rec["false_tickets"] += 1
                            results.append(dict(zone=self.zid[i], status="ticket_false", confidence=round(conf, 2)))
                        elif conf >= r["rescan_threshold"]:
                            self.pending.setdefault(i, []).append(dict(leak_id=None, confidence=conf))
                            results.append(dict(zone=self.zid[i], status="rescan_needed", confidence=round(conf, 2)))
                    self.last_scan[i] = day
                    self.passes[i] = (self.passes[i] + [(day, self.conditions(day, i))])[-r["passes_kept"]:]
        rec["found"] = len(found)
        rec["cadence_ok"] = float((self.days_since_scan(day) <= self.cfg["planner"]["cadence_days"]).mean())
        rec["live_after"] = len(self.live_leaks(day))
        self.last_results, self.new_repairs = results, found
        self.log.append(rec)
        self.day += 1
        return rec

    def _find(self, leak, day, how, found, results, conf=0.9):
        leak["found_day"], leak["found_by"] = day, how
        found.append(leak)
        results.append(dict(zone=self.zid[leak["zone"]], status="ticket_confirmed",
                            confidence=round(conf, 2), leak_id=leak["leak_id"]))

    # ---------- metrics ----------
    def metrics(self) -> dict:
        end = self.day - 1
        ran = [l for l in self.leaks if l["start"] <= end]
        found = [l for l in ran if l["found_day"] is not None]
        leak_days = sum((l["found_day"] or end) - max(l["start"], 1) + 1 for l in ran)
        hidden = [l for l in ran if l["surf_day"] is None or l["surf_day"] > end]
        surfaced = [l for l in ran if l["surf_day"] is not None and 1 <= l["surf_day"] <= end - 1]
        quick = [l for l in surfaced if l["found_day"] is not None and l["found_day"] <= l["surf_day"] + 1]
        log = pd.DataFrame(self.log)
        km = float(log.scan_km.sum())
        return dict(
            leaks_found=len(found),
            hidden_leaks_found=sum(1 for l in hidden if l["found_day"] is not None),
            leak_days=int(leak_days),
            median_days_to_find=float(np.median([l["found_day"] - max(l["start"], 1) for l in found])) if found else float("nan"),
            leaks_per_100km=round(100 * len(found) / km, 3) if km else 0.0,
            flagged_answered_24h=round(len(quick) / len(surfaced), 3) if surfaced else float("nan"),
            cadence_kept=round(float(log.cadence_ok.mean()), 3),
            false_crew_visits=int(log.false_tickets.sum()),
            false_per_100km=round(100 * float(log.false_tickets.sum()) / km, 3) if km else 0.0,
            wasted_stops=int(log.wasted_stops.sum()),
            scan_km=round(km),
        )
