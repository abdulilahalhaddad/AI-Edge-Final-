"""The policies compared in the evaluation, and the loop that runs one of them for N nights."""
from __future__ import annotations

from agents.intake import llm_intake, rule_intake
from agents.planner import collect_must_dos, llm_plan, scripted_plan, template_brief
from sim.feed import build_feed
from sim.world import World
from tools.core import Memory, Session

POLICIES = {
    "rotation": "1. Fixed rotation (longest-unscanned first)",
    "oldest": "2. Oldest pipes first",
    "structured": "3. Risk score + router, structured data only",
    "pipeline": "4a. Same procedure reading the text with keyword rules (no LLM)",
    "agent": "4. Full LLM agent",
}


def plan_day(world: World, day: int, feed: dict, mem: Memory, policy: str, client=None,
             use_matching: bool = True, n_cars: int | None = None):
    """Returns (session, plan, brief, signals)."""
    cfg = world.cfg
    if policy in ("rotation", "oldest"):
        s = Session(world, day, feed, [], mem, n_cars, use_matching=False, use_text=False)
        t = s._table()
        if policy == "rotation":
            t = t.sort_values("days_since_scan", ascending=False).head(60)
            forced = [dict(zone=r.zone, weight=r.days_since_scan,
                           reason=f"rotation: {r.days_since_scan} days since last scan") for r in t.itertuples()]
        else:
            age = world.zones.set_index("zone_id").median_age_years
            t = t[t.days_since_scan >= cfg["planner"]["cadence_days"]].copy()
            t["age"] = t.zone.map(age)
            t = t.sort_values("age", ascending=False).head(60)
            forced = [dict(zone=r.zone, weight=r.age, reason=f"oldest first: {r.age:.0f} years") for r in t.itertuples()]
        plan = s.plan_routes(must_do=collect_must_dos(s), force_include=forced, only_forced=True)
        return s, plan, template_brief(s, plan, f"baseline policy ({policy})"), []
    if policy == "structured":
        s = Session(world, day, feed, [], mem, n_cars, use_matching, use_text=False)
        plan = scripted_plan(s)
        return s, plan, template_brief(s, plan, "risk score and router, structured data only"), []
    if policy == "agent" and client is not None:
        signals = llm_intake(world, day, feed, client, cfg["llm"]["intake_model"])
        s = Session(world, day, feed, signals, mem, n_cars, use_matching)
        plan, brief, _ = llm_plan(s, client)
        return s, plan, brief, signals
    signals = rule_intake(world, day, feed)
    s = Session(world, day, feed, signals, mem, n_cars, use_matching)
    plan = scripted_plan(s)
    return s, plan, template_brief(s, plan), signals


def run_policy(cfg: dict, seed: int, policy: str, days: int | None = None, client=None,
               use_matching: bool = True, log_path=None) -> tuple[dict, World]:
    world, mem = World(cfg, seed, days), Memory()
    for day in range(1, world.days + 1):
        feed = build_feed(world, day)
        s, plan, brief, _ = plan_day(world, day, feed, mem, policy, client, use_matching)
        s.log_decision(brief, log_path)
        world.execute(plan)
    return world.metrics(), world
