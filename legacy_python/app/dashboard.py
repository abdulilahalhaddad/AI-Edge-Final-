"""Aquira Planner dashboard.

    streamlit run app/dashboard.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plotly.graph_objects as go
import streamlit as st

from agents.llm import get_client
from agents.planner import llm_chat, rule_chat
from policies import plan_day
from sim.feed import build_feed
from sim.world import ROOT, World, load_config
from tools.core import Memory

CARS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]       # validated categorical order
RAMP = [[0, "#ffffff"], [0.15, "#cce3fd"], [0.4, "#84b9f3"], [0.7, "#257de0"], [1, "#0e3d7e"]]
INK, INK2, CRIT = "#191919", "#666666", "#dc3c3d"

st.set_page_config(page_title="Aquira Planner", layout="wide")
st.markdown("""<style>
.block-container {padding-top: 1.6rem;}
h1, h2, h3 {color: #0e3d7e !important;}
div[data-testid="stMetric"] {background: #f2f7fd; border: 1px solid #cce3fd; border-radius: 8px; padding: 10px 14px;}
.badge {display:inline-block; padding:2px 10px; border-radius:12px; background:#f2f7fd; border:1px solid #84b9f3; color:#0e3d7e; font-size:0.8rem;}
</style>""", unsafe_allow_html=True)

cfg = load_config()
ss = st.session_state
if "client" not in ss:
    ss.client = get_client()


def reset(seed):
    ss.w, ss.mem = World(cfg, seed), Memory()
    ss.s = ss.brief = ss.signals = ss.feed = None
    ss.chat, ss.msgs, ss.history = [], [], []


if "w" not in ss:
    reset(cfg["sim"]["seeds"][0])
w = ss.w

# ------------------------------------------------------------------ top bar
st.title("Aquira Planner")
mode = "LLM agent" if ss.client else "Rule-based stand-in (no API key set)"
st.markdown(f'<span class="badge">Simulated city · synthetic data</span> &nbsp; '
            f'<span class="badge">Planner: {mode}</span> &nbsp; <span class="badge">Day {w.day} of {w.days}</span>',
            unsafe_allow_html=True)
c1, c2, c3, c4 = st.columns([1, 1, 1, 3])
n_cars = c1.number_input("Cars available tonight", 1, 5, cfg["fleet"]["n_cars"])
done = w.day > w.days
if c2.button("Plan tonight", type="primary", disabled=done, width="stretch"):
    with st.spinner("Reading the feed and planning"):
        ss.feed = build_feed(w, w.day)
        ss.s, _, ss.brief, ss.signals = plan_day(w, w.day, ss.feed, ss.mem,
                                                 "agent" if ss.client else "pipeline", ss.client, n_cars=n_cars)
        ss.chat = []
        ss.msgs = [{"role": "user", "content": f"Tonight's brief, already written:\n\n{ss.brief}"},
                   {"role": "assistant", "content": "Understood. I have tonight's plan in front of me."}]
if c3.button("Approve and run the night", disabled=ss.s is None or done, width="stretch"):
    ss.s.log_decision(ss.brief, ROOT / "outputs" / "decision_log.jsonl")
    rec = w.execute(ss.s.plan)
    ss.history.append(rec)
    ss.s = ss.brief = None
    st.rerun()
if c4.button("Restart simulation"):
    reset(cfg["sim"]["seeds"][0])
    st.rerun()

left, right = st.columns([3, 2], gap="large")

# ------------------------------------------------------------------ map
with left:
    z = w.zones
    R, C, km = cfg["city"]["rows"], cfg["city"]["cols"], cfg["city"]["zone_km"]
    fig = go.Figure()
    if ss.s is not None:
        t = ss.s._table().set_index("zone")
        val = [[float(t.p_leak[w.zid[r * C + c]]) for c in range(C)] for r in range(R)]
        title = "Chance of an unfound leak"
    else:
        d = w.days_since_scan(w.day)
        val = [[int(d[r * C + c]) for c in range(C)] for r in range(R)]
        title = "Days since last scan"
    hover = [[f"<b>{z.zone_id.iloc[r * C + c]}</b> · {z.landmark.iloc[r * C + c]}<br>{z.neighbourhood.iloc[r * C + c]}"
              f"<br>{z.material.iloc[r * C + c]}, {z.median_age_years.iloc[r * C + c]:.0f} yrs, {z.ground.iloc[r * C + c]} ground"
              f"<br>{title}: {val[r][c]:.2f}" if ss.s is not None else
              f"<b>{z.zone_id.iloc[r * C + c]}</b> · {z.landmark.iloc[r * C + c]}<br>{z.neighbourhood.iloc[r * C + c]}"
              f"<br>{title}: {val[r][c]}" for c in range(C)] for r in range(R)]
    fig.add_trace(go.Heatmap(z=val, x=[(c + 0.5) * km for c in range(C)], y=[(r + 0.5) * km for r in range(R)],
                             colorscale=RAMP, xgap=2, ygap=2, hoverinfo="text", text=hover,
                             colorbar=dict(title=dict(text=title, side="right", font=dict(color=INK2, size=11)),
                                           thickness=10, len=0.5, tickfont=dict(color=INK2, size=10))))
    xy = lambda zid: ((z.col.iloc[w.zindex[zid]] + 0.5) * km, (z.row.iloc[w.zindex[zid]] + 0.5) * km)
    dep = ((cfg["city"]["depot_col"] + 0.5) * km, (cfg["city"]["depot_row"] + 0.5) * km)
    if ss.s is not None:
        plan = ss.s.plan
        for car in plan["cars"]:
            pts = [dep] + [xy(s["zone"]) for s in car["stops"]] + [dep]
            col = CARS[(car["car"] - 1) % len(CARS)]
            fig.add_trace(go.Scatter(
                x=[p[0] for p in pts], y=[p[1] for p in pts], mode="lines+markers+text",
                line=dict(color=col, width=2), name=f"Car {car['car']}",
                marker=dict(size=[0] + [15 if s["mode"] == "active" else 11 for s in car["stops"]] + [0], color=col,
                            symbol=["circle"] + ["diamond" if s["mode"] == "active" else "circle" for s in car["stops"]] + ["circle"],
                            line=dict(color="#ffffff", width=2)),
                text=[""] + [str(k + 1) for k in range(len(car["stops"]))] + [""],
                textposition="top center", textfont=dict(color=INK, size=10),
                hovertext=["Depot"] + [f"Car {car['car']}, stop {k + 1} at {s['eta']}<br><b>{s['zone']}</b> ({s['mode']})<br>{s['reason'][:90]}"
                                       for k, s in enumerate(car["stops"])] + ["Depot"], hoverinfo="text"))
        closed = list(ss.s.closed)
        if closed:
            fig.add_trace(go.Scatter(x=[xy(c)[0] for c in closed], y=[xy(c)[1] for c in closed], mode="markers",
                                     marker=dict(symbol="x", size=11, color=CRIT, line=dict(width=1, color="#ffffff")),
                                     name="Closed road", hovertext=[f"{c}: closed ({ss.s.closed[c]})" for c in closed], hoverinfo="text"))
        held = [e["zone"] for e in plan["excluded"] if e["zone"] in w.zindex][:60]
        if held:
            fig.add_trace(go.Scatter(x=[xy(c)[0] for c in held], y=[xy(c)[1] for c in held], mode="markers",
                                     marker=dict(symbol="square-open", size=10, color=INK2, line=dict(width=1.5)),
                                     name="Held back", hovertext=[f"{e['zone']}: {e['reason']}" for e in plan["excluded"]][:60], hoverinfo="text"))
    fig.add_trace(go.Scatter(x=[dep[0]], y=[dep[1]], mode="markers", name="Depot",
                             marker=dict(symbol="star", size=14, color=INK, line=dict(width=1.5, color="#ffffff")), hoverinfo="name"))
    fig.update_layout(height=760, margin=dict(l=10, r=10, t=30, b=10), plot_bgcolor="#ffffff", paper_bgcolor="#ffffff",
                      legend=dict(orientation="h", y=1.03, x=0, font=dict(color=INK, size=12)),
                      xaxis=dict(title=dict(text="km east of the coast", font=dict(color=INK2, size=11)), showgrid=False, zeroline=False,
                                 tickfont=dict(color=INK2, size=10), constrain="domain"),
                      yaxis=dict(title=dict(text="km north", font=dict(color=INK2, size=11)), showgrid=False, zeroline=False,
                                 tickfont=dict(color=INK2, size=10), scaleanchor="x"))
    st.plotly_chart(fig, width="stretch")
    st.caption("Schematic grid of 300 zones, 2 km each; the west edge is the coast. Numbered circles are full passive "
               "scans; diamonds are targeted (active) scans. Routes return to the depot.")

# ------------------------------------------------------------------ right panel
with right:
    tabs = st.tabs(["Brief", "Chat", "Feed", "Plan table", "Evaluation"])
    with tabs[0]:
        if ss.s is None:
            st.info("Press **Plan tonight** to read today's feed and build a plan." if not done else "The simulation has finished.")
        else:
            st.markdown(ss.brief)
            v = ss.s.validate_plan()
            st.markdown("**Rule check:** passed." if v["ok"] else "**Rule check failed:** " + "; ".join(v["violations"]))
    with tabs[1]:
        if ss.s is None:
            st.info("Build a plan first, then ask about it or change it here.")
        else:
            for role, text in ss.chat:
                st.chat_message(role).markdown(text)
            q = st.chat_input("Ask why, give an instruction, or try a what-if")
            if q:
                with st.spinner("Thinking"):
                    if ss.client:
                        reply, ss.msgs = llm_chat(ss.s, ss.client, ss.msgs, q)
                    else:
                        reply = rule_chat(ss.s, q)
                ss.chat += [("user", q), ("assistant", reply)]
                st.rerun()
    with tabs[2]:
        if ss.feed is None:
            st.info("The day's feed appears here after planning.")
        else:
            sig = {s["item_id"]: s for s in (ss.signals or [])}
            st.caption(f"{len(ss.feed['items'])} items today. {ss.feed['weather']}")
            for it in ss.feed["items"]:
                s = sig.get(it["item_id"])
                head = f"**{it['item_id']} · {it['kind'].replace('_', ' ')}**"
                if "text" in it:
                    st.markdown(f"{head}\n\n{it['text']}")
                    if s:
                        st.caption(f"Read as: {s['signal_type']} · zones {', '.join(s['zones']) or 'none'} · "
                                   f"confidence {s.get('location_confidence', '')}"
                                   + (f" · duplicate of {s['duplicate_of']}" if s.get("duplicate_of") else ""))
                    if it.get("photo_id"):
                        st.image(str(ROOT / "data" / "photos" / it["photo_id"]), width=240)
                else:
                    st.markdown(f"{head}: zone {it['zone']}, {it['severity']} severity")
                st.divider()
    with tabs[3]:
        if ss.s is not None:
            rows = [dict(car=c["car"], stop=k + 1, eta=s["eta"], zone=s["zone"], mode=s["mode"], reason=s["reason"],
                         sources=", ".join(s["sources"])) for c in ss.s.plan["cars"] for k, s in enumerate(c["stops"])]
            st.dataframe(rows, width="stretch", hide_index=True)
        else:
            st.info("No plan yet.")
    with tabs[4]:
        res = ROOT / "outputs" / "results"
        if (res / "results.md").exists():
            st.image(str(res / "policies.png"))
            st.markdown((res / "results.md").read_text(encoding="utf-8").replace("![policies](policies.png)", ""))
        else:
            st.info("Run `python -m eval.run_all` to produce the evaluation.")

# ------------------------------------------------------------------ running totals
st.subheader("Simulation so far")
if ss.history:
    m = w.metrics()
    k = st.columns(6)
    k[0].metric("Nights run", len(ss.history))
    k[1].metric("Leaks found", m["leaks_found"])
    k[2].metric("Hidden leaks found", m["hidden_leaks_found"])
    k[3].metric("Median days to find", m["median_days_to_find"])
    k[4].metric("False crew visits", m["false_crew_visits"])
    k[5].metric("Cadence kept", f"{m['cadence_kept']:.0%}")
    last = w.last_results
    st.caption("Last night: " + (", ".join(f"{r['zone']} {r['status'].replace('_', ' ')}" for r in last) or "no detections") + ".")
else:
    st.caption("No nights run yet. Totals appear after you approve the first plan.")
