"""Runs the whole evaluation and writes outputs/results/.

    python -m eval.run_all                 # no API key: baselines and the rule-based stand-in
    python -m eval.run_all --agent         # with ANTHROPIC_API_KEY set: adds the LLM agent
    python -m eval.run_all --agent --agent-seeds 3 --scenario-runs 3

Tests: A policies, B weather matching, C scenarios, D extraction accuracy, F cost.
"""
from __future__ import annotations

import argparse
import json
import time

import pandas as pd

from agents.intake import llm_intake, rule_intake
from agents.llm import get_client
from eval.scenarios import run_scenarios
from policies import POLICIES, run_policy
from sim.feed import build_feed
from sim.world import ROOT, World, load_config

OUT = ROOT / "outputs" / "results"
BLUE, GRID, INK, INK2 = "#257de0", "#e7e7e7", "#191919", "#666666"
SHOW = [("leaks_found", "Leaks found in 30 nights"),
        ("leak_days", "Leak-days: days leaks ran unfound"),
        ("false_per_100km", "False crew visits per 100 km scanned"),
        ("wasted_stops", "Stops wasted on closed roads")]


def extraction_test(cfg, client=None, days=30) -> pd.DataFrame:
    """Compare extracted signals with the true labels, by method and language."""
    rows = []
    w = World(cfg, 99, days)
    for day in range(1, days + 1):
        feed = build_feed(w, day)
        methods = {"keyword rules": rule_intake(w, day, feed)}
        if client:
            methods["LLM intake"] = llm_intake(w, day, feed, client, cfg["llm"]["intake_model"])
        lang = {i["item_id"]: i.get("lang", "en") for i in feed["items"]}
        for name, sigs in methods.items():
            got = {s["item_id"]: s for s in sigs}
            for item_id, true in feed["labels"].items():
                s = got.get(item_id, {})
                zones_true = set(true.get("zones") or ([true["zone"]] if true.get("zone") else []))
                rows.append(dict(method=name, lang=lang[item_id], true_type=true["type"],
                                 type_ok=s.get("signal_type") == true["type"],
                                 zone_ok=(set(s.get("zones", [])) == zones_true) if not true.get("vague")
                                 else (s.get("location_confidence", 1) < 0.5 or not s.get("zones"))))
        w.execute(dict(cars=[]))          # advance the world a day without scanning
    return pd.DataFrame(rows)


def chart(summary: pd.DataFrame, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.6), dpi=150, sharey=True)
    labels = [POLICIES[p].split(" (")[0] for p in summary.index]
    for ax, (col, title) in zip(axes.ravel(), SHOW):
        lo, hi, mean = summary[(col, "min")], summary[(col, "max")], summary[(col, "mean")]
        ys = range(len(labels))[::-1]
        ax.barh(list(ys), mean, height=0.55, color=BLUE)
        ax.hlines(list(ys), lo, hi, color=INK, linewidth=1.2)        # range across seeds
        for y, m in zip(ys, mean):
            ax.text(hi.max() * 1.03, y, f"{m:.2f}" if m < 1 else f"{m:,.1f}" if m < 10 else f"{m:,.0f}", va="center", fontsize=8, color=INK)
        ax.set_yticks(list(ys), labels, fontsize=8, color=INK)
        ax.set_title(title, fontsize=9.5, color=INK, loc="left", pad=8)
        ax.set_xlim(0, hi.max() * 1.18)
        ax.tick_params(axis="x", labelsize=7.5, colors=INK2, length=0)
        ax.tick_params(axis="y", length=0)
        ax.grid(axis="x", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color("#c2c2c2")
    fig.suptitle("Simulated city, 30 nights, 3 cars. Bars are the mean over seeds; black lines show the range.",
                 fontsize=9, color=INK2, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", action="store_true", help="include the LLM agent (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--agent-seeds", type=int, default=1)
    ap.add_argument("--scenario-runs", type=int, default=3)
    ap.add_argument("--days", type=int, default=None)
    a = ap.parse_args()
    cfg = load_config()
    client = get_client() if a.agent else None
    if a.agent and client is None:
        raise SystemExit("--agent needs ANTHROPIC_API_KEY in the environment")
    OUT.mkdir(parents=True, exist_ok=True)
    seeds = cfg["sim"]["seeds"]

    # A. policies
    rows = []
    for pol in ["rotation", "oldest", "structured", "pipeline"] + (["agent"] if client else []):
        for seed in (seeds[: a.agent_seeds] if pol == "agent" else seeds):
            t = time.time()
            m, _ = run_policy(cfg, seed, pol, a.days, client)
            rows.append(dict(policy=pol, seed=seed, **m))
            print(f"A  {pol:<11} seed {seed}: {m['leaks_found']} leaks found, {m['leak_days']} leak-days ({time.time() - t:.0f}s)")
    runs = pd.DataFrame(rows)
    runs.to_csv(OUT / "policy_runs.csv", index=False)
    order = [p for p in POLICIES if p in set(runs.policy)]
    summary = runs.drop(columns="seed").groupby("policy").agg(["mean", "min", "max"]).loc[order]
    chart(summary, OUT / "policies.png")

    # B. weather matching on / off
    rows = []
    for pol in ["pipeline"] + (["agent"] if client else []):
        for seed in (seeds[: a.agent_seeds] if pol == "agent" else seeds):
            for on in (True, False):
                m, _ = run_policy(cfg, seed, pol, a.days, client, use_matching=on)
                rows.append(dict(policy=pol, seed=seed, matching="on" if on else "off", **m))
    match = pd.DataFrame(rows)
    match.to_csv(OUT / "matching_runs.csv", index=False)

    # C. scenarios
    scen = run_scenarios(cfg, None, 1)
    scen["planner"] = "keyword rules + fixed procedure"
    if client:
        s2 = run_scenarios(cfg, client, a.scenario_runs)
        s2["planner"] = "LLM agent"
        scen = pd.concat([scen, s2])
    scen.to_csv(OUT / "scenarios.csv", index=False)

    # D. extraction
    ext = extraction_test(cfg, client)
    ext.to_csv(OUT / "extraction_items.csv", index=False)

    # Report
    mean = runs.drop(columns="seed").groupby("policy").mean(numeric_only=True).loc[order]
    mean.insert(0, "policy_name", [POLICIES[p] for p in order])
    L = ["# Evaluation results", "",
         f"Synthetic city, {a.days or cfg['sim']['days']} nights, {cfg['fleet']['n_cars']} cars, seeds {seeds}. "
         "All figures come from the simulator, not from real leaks.", ""]
    if not client:
        L += ["**The LLM agent was not run (no API key).** Row 4a is the same procedure with keyword rules "
              "reading the text. It shows what the text is worth when read by simple rules on templated "
              "text; it is not a result for the agent.", ""]
    L += ["## A. Policies (mean over seeds)", "", mean.round(2).to_markdown(index=False), "",
          "![policies](policies.png)", "",
          "## B. Weather matching (mean over seeds)", "",
          match.groupby(["policy", "matching"])[["leaks_found", "leak_days", "false_crew_visits", "false_per_100km"]]
          .mean().round(3).to_markdown(), "",
          "## C. Scenarios", "",
          scen.groupby(["planner", "scenario"]).passed.agg(["mean", "count"]).rename(
              columns={"mean": "pass_rate", "count": "runs"}).round(2).to_markdown(), "",
          "Failures:", ""]
    for r in scen[~scen.passed].itertuples():
        L.append(f"- **{r.scenario}** ({r.planner}): {r.detail}")
    L += ["", "## D. Extraction accuracy", "",
          ext.groupby(["method", "lang"])[["type_ok", "zone_ok"]].mean().round(3).to_markdown(), "",
          "By true type:", "",
          ext.groupby(["method", "true_type"]).type_ok.agg(["mean", "count"]).round(3).to_markdown(), ""]
    if client:
        L += ["## F. Cost", "", f"{client.calls} LLM calls, {client.tokens_in:,} input tokens, "
              f"{client.tokens_out:,} output tokens across this whole evaluation.", ""]
    (OUT / "results.md").write_text("\n".join(L), encoding="utf-8")
    json.dump(dict(agent_run=bool(client)), open(OUT / "meta.json", "w"))
    print(f"\nwrote {OUT / 'results.md'}")


if __name__ == "__main__":
    main()
