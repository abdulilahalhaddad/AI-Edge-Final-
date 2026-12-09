# Aquira Planner

An AI agent that decides, each day, where a fleet of leak-detecting radar vehicles drives that night
on Atlanta's street network, and explains the plan to a water utility's operations lead.
MIT 15.071 The AI Edge (Fall 2026), Project 2. Hosted page: https://claude.ai/artifact/FFasDuS3crjok7nMD8S5Sz

**Only the streets are real.** Pipes, soil, leaks, weather, service requests, landmarks and photos are
synthetic. Results show the planner works under the simulator's assumptions, not that radar finds real leaks.

| Reviewing the agent's plan | The approved night, played back |
|---|---|
| ![Plan and brief](docs/plan.jpg) | ![Night playback](docs/night.jpg) |

## Architecture

```
web/atlanta.js   Atlanta street network (13,211 intersections, 18,301 segments, ~2,800 km) in 151 zones
                 of 1.6 km, with neighbourhood names and estimated busy corridors
web/sim.js       SIMULATOR  hidden leaks, weather, closures, mocked radar, the daily feed
                 TOOLS      get_daily_feed, score_zones, check_suitability, search_incidents,
                            plan_routes, validate_plan, explain_stop
                 STAND-IN   keyword intake + fixed procedure (fallback, and a baseline)
                 BASELINES  fixed rotation, oldest pipes first, risk score on structured data only
                 SCENARIOS  12 controlled days, each with a pass rule
web/index.html   THE PAGE   map, brief, chat, feed, plan, agent trace, evaluation, chart, decision log.
                            Calls the LLM (Claude) for photo reading, intake, planning and chat.
```

- **The LLM agent** reads free text (English and Spanish) and photos, decides what is a leak, a duplicate
  or run-off, builds the must-do list, follows the lead's instructions in chat, and writes the brief.
  It never states a number that did not come from a tool.
- **Risk score:** Poisson regression on zone attributes blended with five-year leak history, accumulated
  over days since the last scan, multiplied by the agent's signals.
- **Router:** cheapest insertion plus 2-opt over zones, penalising busy corridors outside 23:00 to 05:00,
  then a street-level tour driving every two-way street once in each direction.
- **Validator:** no closed streets, shift not exceeded, every flagged area routed or deferred with a
  reason. If the agent's plan fails, the fixed procedure replaces it and the brief says so.

The daily loop on the page is plan, review, approve, report. Approving plays the night on the map; the
playback is display only, since the simulator computes the night's results at approval.
All parameters are at the top of `web/sim.js` (`CFG`). All are assumptions.

## Setup and usage

No install and no API key: the hosted page uses the host's built-in Claude access. Needs Python 3 and Node.

```bash
python web/prep_atlanta.py     # rebuild web/atlanta.js from web/data_src
node web/eval.js               # baselines, weather-matching test, stand-in scenarios -> eval_results.json
python web/build.py            # writes web/dist/ (index.html, sim.js, atlanta.js, photos/)
cd web/dist && python -m http.server    # view locally; without Claude access the stand-in plans
```

On the page: **Plan tonight**, read the brief, question or change it in **Chat**, then **Approve and run
the night**. **Run hands-free** does all of that with one press. **Agent trace** lists every model and tool call.

## Evaluation

`node web/eval.js`, 30 nights, 2 cars, mean of 3 simulated cities (also shown in the Evaluation tab):

| Policy | Leaks found | Leak-days | Water lost, m³ |
|---|---|---|---|
| Fixed rotation | 33.7 | 1,871 | 67,714 |
| Oldest pipes first | 51.0 | 1,662 | 61,401 |
| Risk score, structured data only | 52.3 | 1,565 | 56,461 |
| Keyword rules reading the text (the stand-in, not the agent) | 69.7 | 1,231 | 35,433 |

- **The agent itself** is measured on the page: every approved night is compared with three baselines on
  the same city, and 12 scenario tests (closures, capacity, run-off, duplicates, injected instructions,
  Spanish, the lead's override, the traffic window) can be run live against Claude. Those runs are not
  stored in this repository.
- **A failure mode:** the stand-in passes 11 of 12 scenarios. It fails "wet road in a zone where
  sprinklers ran today", because keywords cannot tell that a vague complaint is run-off.
- **Weather matching** (comparing a scan with a pass in similar conditions): 69.7 leaks with, 66.3 without.

## Known limitations

- The team wrote the simulator, so the text carries the information we put there, from a small set of
  templates. Real requests would be far messier.
- The street data is an OpenStreetMap extract (© OpenStreetMap contributors, ODbL) copied from a
  third-party repository that states no licence; see `web/data_src/SOURCES.md`.
- No road names or classes: busy corridors are estimated from network shape; freeways are not excluded.
- Routes are valid but not optimal; about a third of driving is between jobs.
- The radar is a probability model. Photos are schematic drawings. Landmark names are invented.
- Water and cost figures use placeholder leak flows (8, 40, 150 m³ a day) and a placeholder price.

`legacy_python/` is the first prototype (a grid city with a Streamlit dashboard), kept for reference only.
