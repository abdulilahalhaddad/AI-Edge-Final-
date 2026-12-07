// Offline evaluation on the Atlanta network: baseline policies, weather matching, and the scenario tests
// run with the rule-based stand-in. The Claude agent is evaluated in the hosted page (Evaluation tab).
//   node web/eval.js          -> writes web/eval_results.json
const A = require("./sim.js"), fs = require("fs"), path = require("path");
const seeds = A.CFG.sim.seeds, keys = ["leaks_found", "hidden_leaks_found", "leak_days", "water_lost_m3", "median_days_to_find", "cadence_kept", "false_crew_visits", "wasted_stops", "scan_km", "deadhead_km", "busy_hours_outside_quiet"];
const mean = (runs, k) => runs.reduce((a, r) => a + r[k], 0) / runs.length, out = {nights:30, cars:A.CFG.fleet.n_cars, seeds, policies:[], matching:[], scenarios:[]};
for (const p of ["rotation", "oldest", "structured", "pipeline"]){ const runs = seeds.map(s => A.runPolicy(s, p, 30));
  out.policies.push({policy:p, name:A.POLICY_NAMES[p], ...Object.fromEntries(keys.map(k => [k, +mean(runs, k).toFixed(2)])), min:Math.min(...runs.map(r => r.leaks_found)), max:Math.max(...runs.map(r => r.leaks_found))}); }
for (const on of [true, false]){ const runs = seeds.map(s => A.runPolicy(s, "pipeline", 30, {useMatching:on})); out.matching.push({matching:on ? "on" : "off", ...Object.fromEntries(keys.map(k => [k, +mean(runs, k).toFixed(2)]))}); }
for (const sc of A.scenarios()){ const app = A.create(); app.reset(77); app.start_day(sc.cars || 2, {items:sc.items}); app.set_signals(null); const r = app.scripted(); let reply = ""; if (sc.chat) reply = app.chat(sc.chat).reply;
  out.scenarios.push({id:sc.id, pass:!!sc.check(app.session().plan, {session:app.session(), brief:r.brief, reply})}); }
fs.writeFileSync(path.join(__dirname, "eval_results.json"), JSON.stringify(out, null, 1));
console.table(out.policies.map(({name, leaks_found, min, max, leak_days, water_lost_m3, false_crew_visits, wasted_stops}) => ({name, leaks_found, min, max, leak_days, water_lost_m3, false_crew_visits, wasted_stops})));
console.table(out.matching.map(({matching, leaks_found, leak_days, false_crew_visits}) => ({matching, leaks_found, leak_days, false_crew_visits})));
console.log("scenarios passed by the stand-in:", out.scenarios.filter(s => s.pass).length, "of", out.scenarios.length, "| failed:", out.scenarios.filter(s => !s.pass).map(s => s.id).join(", "));
