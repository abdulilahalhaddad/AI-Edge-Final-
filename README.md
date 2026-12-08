# Aquira Planner

An AI agent that decides, each day, where a fleet of leak-detecting radar vehicles drives that night
on Atlanta's street network, and explains the plan to the operations lead. MIT 15.071 (Fall 2026), Project 2.

**Only the streets are real.** Pipes, soil, leaks, weather, service requests, landmarks and photos are
synthetic. Results show the planner works under the simulator's assumptions, not that radar finds real leaks.

## Architecture

```
web/atlanta.js   Atlanta street network (13,211 intersections, 18,301 segments, ~2,800 km), cut into
                 151 zones of 1.6 km, with neighbourhood names and estimated busy corridors
web/sim.js       SIMULATOR   hidden leaks, weather (rain, freeze), closures, mocked radar, daily feed
                 TOOLS       get_daily_feed · score_zones · check_suitability · search_incidents
                             plan_routes · validate_plan · explain_stop
                 STAND-IN    keyword intake + fixed procedure (fallback, and a baseline)
                 BASELINES   fixed rotation · oldest pipes first · risk score on structured data only
                 SCENARIOS   12 controlled days, each with a pass rule
web/index.html   THE PAGE    map, brief, chat, feed, plan, agent trace, evaluation, trend chart, log.
                             Calls the LLM (Claude) for photo reading, intake, planning and chat.
```

Division of labour:

- **The LLM agent** reads free text (English and Spanish) and photos, decides what is a leak, a
  duplicate or run-off, builds the must-do list, chooses what to hold back or force, follows the
  lead's instructions, and writes the brief. It never states a number that did not come from a tool.
- **Risk score:** Poisson regression on zone attributes blended with five-year leak history,
  accumulated over days since the last scan, multiplied by the agent's signals.
- **Router:** cheapest insertion plus 2-opt over zones, with a penalty for scanning busy corridors
  outside 23:00 to 05:00; then a street-level tour of each zone that drives every two-way street once
  in each direction (mains run on both sides) and one-way streets once.
- **Validator:** no closed streets, shift not exceeded, every flagged area routed or deferred with a reason.
  If the agent's plan fails, the fixed procedure replaces it and the brief says so.

All parameters are at the top of `web/sim.js` (`CFG`). All are assumptions.

## The page

The map fills the screen and one floating panel on it always holds the next step of the daily loop
(plan, review, run the night, report). Approving a plan plays the night on the map: the map turns
navy, a clock runs from 21:00, the cars trace their routes and each confirmed leak appears when a
car reaches it. The playback is display only; the night's results are computed by the simulator
the moment the plan is approved. **Run hands-free** plans, pauses on the plan, approves and plays
the night without further clicks, for demos. With reduced motion set, the playback is skipped.

## Setup and usage

The page needs no install. Hosted version: see the project portfolio link. The LLM calls use the
host's built-in Claude access, so no API key is stored anywhere.

```bash
python web/prep_atlanta.py     # rebuild web/atlanta.js from web/data_src (needs only Python 3)
node web/eval.js               # baselines, weather-matching test and stand-in scenario results
python web/build.py            # writes web/dist/ (index.html, sim.js, atlanta.js, photos/)
```

To view locally: `cd web/dist && python -m http.server` and open the address it prints. Locally there
is no Claude access, so the page runs the stand-in.

## Evaluation

| Test | Where | What it measures |
|---|---|---|
| Baseline policies | `node web/eval.js`, Evaluation tab | 30 nights x 3 seeds: leaks found, leak-days, water lost |
| Live comparison | The page, every approved night | This session against three baselines on the same city |
| Scenario tests | Evaluation tab, "Run all with Claude" | 12 pass rules: closures, capacity, run-off, duplicates, injected instructions, Spanish, the lead's override, traffic window |
| Agent trace | Agent trace tab | Every model call and tool call, with inputs and outputs |
| Weather matching | `node web/eval.js` | The same policy with and without condition matching |

## Known limitations

- The team wrote the simulator, so the text carries the information we put there, and it comes from
  a small set of templates. Real requests would be far messier.
- The street data is an OpenStreetMap extract taken from a third-party repository with no stated
  licence (see `web/data_src/SOURCES.md`). Re-export from OpenStreetMap before publishing.
- No road names or classes: busy corridors are estimated from network shape, and freeways are not excluded.
- Street-level routes are valid but not optimal; about a third of driving is between jobs.
- The radar is a probability model. Photos are schematic drawings. Landmark names are invented.
- Water and cost figures use placeholder leak flows and a placeholder price.

`legacy_python/` holds the first prototype (a schematic grid city in Python with a Streamlit
dashboard). It is superseded by `web/` and kept only for reference.
