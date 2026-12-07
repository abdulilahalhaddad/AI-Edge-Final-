"""Bridge between the web page and the Python simulator and tools. Every function returns JSON text.

The web page (web/index.html) runs this file in the browser through Pyodide. The LLM calls are
made by the page; this module only holds the world, the tools and the rule-based stand-in.
"""
import json

from agents.intake import SIGNAL_TYPES, gazetteer, rule_intake, text_items
from agents.intake import INTAKE_SYSTEM
from agents.planner import CHAT_ADDENDUM, PLANNER_SYSTEM, TOOLS as TOOL_DEFS, rule_chat, scripted_plan, template_brief
from sim.feed import build_feed
from sim.world import World, load_config
from tools.core import Memory, Session

S = {}
TOOLS = {"get_daily_feed", "score_zones", "check_suitability", "search_incidents",
         "plan_routes", "validate_plan", "explain_stop"}


def _default(o):
    try:
        return o.item()
    except AttributeError:
        return str(o)


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if hasattr(x, "item") and not isinstance(x, (str, bytes)):
        x = x.item()
    if isinstance(x, float) and x != x:          # NaN is not valid JSON
        return None
    return x


def _j(x) -> str:
    return json.dumps(_clean(x), ensure_ascii=False, default=_default)


def reset(seed=11) -> str:
    cfg = load_config()
    S.update(cfg=cfg, w=World(cfg, int(seed)), mem=Memory(), feed=None, s=None, signals=None, history=[])
    return state()


def zones() -> str:
    z = S["w"].zones
    return _j([dict(zone=r.zone_id, row=r.row, col=r.col, landmark=r.landmark, neighbourhood=r.neighbourhood,
                    material=r.material, age=r.median_age_years, ground=r.ground, pipe_km=r.pipe_km)
               for r in z.itertuples()])


def state() -> str:
    w = S["w"]
    out = dict(day=w.day, days=w.days, done=w.day > w.days, nights=len(S["history"]),
               days_since=[int(x) for x in w.days_since_scan(w.day)], last_results=w.last_results,
               depot=[w.cfg["city"]["depot_row"], w.cfg["city"]["depot_col"]],
               rows=w.cfg["city"]["rows"], cols=w.cfg["city"]["cols"], cars=w.cfg["fleet"]["n_cars"])
    if S["history"]:
        out["metrics"] = w.metrics()
    return _j(out)


def start_day(n_cars=3) -> str:
    w = S["w"]
    S["n_cars"] = int(n_cars)
    S["feed"] = feed = build_feed(w, w.day)
    S["s"] = S["signals"] = None
    items = [{k: v for k, v in it.items()} for it in feed["items"]]
    payload = dict(day=w.day, weather=feed["weather"], gazetteer=gazetteer(w, w.day),
                   items=[dict(item_id=i["item_id"], kind=i["kind"], text=i["text"]) for i in text_items(feed)])
    return _j(dict(items=items, weather=feed["weather"], intake_payload=payload))


def set_signals(signals_json=None) -> str:
    """signals_json: the LLM intake's JSON array, or None to use the keyword rules."""
    w, feed = S["w"], S["feed"]
    if signals_json is None:
        signals = rule_intake(w, w.day, feed)
    else:
        kinds = {i["item_id"]: i["kind"] for i in text_items(feed)}
        signals = []
        for s in json.loads(signals_json):
            if not isinstance(s, dict) or s.get("item_id") not in kinds:
                continue
            s["kind"] = kinds[s["item_id"]]
            s["zones"] = [z for z in (s.get("zones") or []) if z in w.zindex]
            if s.get("signal_type") not in SIGNAL_TYPES:
                s["signal_type"] = "irrelevant"
            try:
                s["location_confidence"] = float(s.get("location_confidence", 0.5))
            except (TypeError, ValueError):
                s["location_confidence"] = 0.5
            c = s.get("closure")
            if c:
                try:
                    s["closure"] = dict(zones=[z for z in c.get("zones", []) if z in w.zindex],
                                        start=int(c["start"]), end=int(c["end"]))
                except (KeyError, TypeError, ValueError, AttributeError):
                    s["closure"] = None
            s["summary"] = str(s.get("summary", ""))[:200]
            signals.append(s)
    S["signals"] = signals
    S["s"] = Session(w, w.day, feed, signals, S["mem"], S["n_cars"])
    return _j(signals)


def tool(name, args_json="{}") -> str:
    if name not in TOOLS:
        return _j(dict(error=f"unknown tool {name}"))
    s = S["s"]
    try:
        args = json.loads(args_json or "{}")
        s.calls.append(name)
        return _j(getattr(s, name)(**args))
    except Exception as e:                       # the model sees the error and can correct itself
        return _j(dict(error=f"{type(e).__name__}: {e}"))


def scripted() -> str:
    s = S["s"]
    plan = scripted_plan(s)
    return _j(dict(brief=template_brief(s, plan), **_view()))


def finalize() -> str:
    """After the LLM planner: keep its plan if it validates, otherwise fall back."""
    s = S["s"]
    if s.plan is None or not s.validate_plan()["ok"]:
        plan = scripted_plan(s)
        plan["warnings"].append("The agent's plan failed validation; this is the fallback plan.")
        return _j(dict(fallback=True, brief=template_brief(s, plan, "fallback procedure"), **_view()))
    return _j(dict(fallback=False, **_view()))


def _view() -> dict:
    s = S["s"]
    t = s._table()
    return dict(plan=s.plan, validation=s.validate_plan(), p_leak=[round(float(x), 4) for x in t.p_leak],
                closed=s.closed, tool_calls=s.calls)


def view() -> str:
    return _j(_view())


def chat(text) -> str:
    return _j(dict(reply=rule_chat(S["s"], text), **_view()))


def approve(brief="") -> str:
    s, w = S["s"], S["w"]
    s.log_decision(brief)
    S["history"].append(w.execute(s.plan))
    S["s"] = S["signals"] = S["feed"] = None
    return state()


def prompts() -> str:
    """The same prompts and tool definitions the Python agent uses, for the page's LLM calls."""
    return _j(dict(intake=INTAKE_SYSTEM, planner=PLANNER_SYSTEM, chat=CHAT_ADDENDUM, tools=TOOL_DEFS))
