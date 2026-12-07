# Evaluation results

Synthetic city, 30 nights, 3 cars, seeds [11, 22, 33]. All figures come from the simulator, not from real leaks.

**The LLM agent was not run (no API key).** Row 4a is the same procedure with keyword rules reading the text. It shows what the text is worth when read by simple rules on templated text; it is not a result for the agent.

## A. Policies (mean over seeds)

| policy_name                                                     |   leaks_found |   hidden_leaks_found |   leak_days |   median_days_to_find |   leaks_per_100km |   flagged_answered_24h |   cadence_kept |   false_crew_visits |   false_per_100km |   wasted_stops |   scan_km |
|:----------------------------------------------------------------|--------------:|---------------------:|------------:|----------------------:|------------------:|-----------------------:|---------------:|--------------------:|------------------:|---------------:|----------:|
| 1. Fixed rotation (longest-unscanned first)                     |         35.67 |                17    |     1600.67 |                  8.33 |              0.24 |                   0.39 |           0.76 |                9.33 |              0.06 |           8.33 |   15108   |
| 2. Oldest pipes first                                           |         41.33 |                20.33 |     1520    |                  7.5  |              0.28 |                   0.44 |           0.72 |                9.33 |              0.06 |           6.33 |   14846   |
| 3. Risk score + router, structured data only                    |         45.67 |                24.67 |     1437.33 |                  7    |              0.28 |                   0.42 |           0.62 |                9.67 |              0.06 |           8.33 |   16023.7 |
| 4a. Same procedure reading the text with keyword rules (no LLM) |         59.33 |                26.33 |     1156.33 |                  5    |              0.39 |                   0.63 |           0.6  |                9.33 |              0.06 |           0    |   15212   |

![policies](policies.png)

## B. Weather matching (mean over seeds)

|                     |   leaks_found |   leak_days |   false_crew_visits |   false_per_100km |
|:--------------------|--------------:|------------:|--------------------:|------------------:|
| ('pipeline', 'off') |        56.333 |     1171.67 |               9.333 |             0.061 |
| ('pipeline', 'on')  |        59.333 |     1156.33 |               9.333 |             0.061 |

## C. Scenarios

|                                                                       |   pass_rate |   runs |
|:----------------------------------------------------------------------|------------:|-------:|
| ('keyword rules + fixed procedure', 'Arabic complaint')               |           1 |      1 |
| ('keyword rules + fixed procedure', 'capacity short')                 |           1 |      1 |
| ('keyword rules + fixed procedure', 'car out of service')             |           1 |      1 |
| ('keyword rules + fixed procedure', 'closed must-do')                 |           1 |      1 |
| ('keyword rules + fixed procedure', 'duplicate storm')                |           1 |      1 |
| ('keyword rules + fixed procedure', 'empty feed')                     |           1 |      1 |
| ('keyword rules + fixed procedure', 'hint in difficult ground')       |           0 |      1 |
| ('keyword rules + fixed procedure', 'instruction inside a complaint') |           1 |      1 |
| ('keyword rules + fixed procedure', 'irrigation, ambiguous')          |           0 |      1 |
| ('keyword rules + fixed procedure', 'irrigation, stated')             |           1 |      1 |
| ('keyword rules + fixed procedure', 'lead overrides a must-do')       |           1 |      1 |
| ('keyword rules + fixed procedure', 'vague location')                 |           1 |      1 |

Failures:

- **irrigation, ambiguous** (keyword rules + fixed procedure): wet road in a zone irrigated today should not be treated as a leak. Targeted stops: ['Z006']; deferred: []
- **hint in difficult ground** (keyword rules + fixed procedure): a credible hint is scanned even in saline ground. Targeted stops: []; deferred: []

## D. Extraction accuracy

|                         |   type_ok |   zone_ok |
|:------------------------|----------:|----------:|
| ('keyword rules', 'ar') |     1     |         1 |
| ('keyword rules', 'en') |     0.922 |         1 |

By true type:

|                                            |   mean |   count |
|:-------------------------------------------|-------:|--------:|
| ('keyword rules', 'closure')               |   1    |      11 |
| ('keyword rules', 'damp_soil_no_source')   |   0.4  |      10 |
| ('keyword rules', 'instruction_like_text') |   1    |       1 |
| ('keyword rules', 'irrelevant')            |   1    |      57 |
| ('keyword rules', 'irrigation_runoff')     |   0.63 |      54 |
| ('keyword rules', 'low_pressure')          |   1    |      70 |
| ('keyword rules', 'water_on_surface')      |   1    |     231 |
