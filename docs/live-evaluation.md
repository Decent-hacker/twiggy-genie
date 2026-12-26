# Live evaluation: PARTIAL

Origin: https://twiggy-production-335f72fe.up.railway.app  
Passed 36 of 40 rows (90.0%).

## Separated outcomes

| Group | Count | IDs |
| --- | --- | --- |
| infrastructure failures | 0 | - |
| no matches | 4 | 15, 20, 29, 34 |
| provider fallbacks | 3 | 29, 30, 31 |

## Verification

- Summary recomputed independently: OK.

# Evaluation report

## Overview

| Metric | Value |
| --- | --- |
| Rows | 40 |
| Distinct texts | 13 |
| Successful rows | 36 / 40 |
| Success rate | 90.0% |
| Violations (total) | 0 |
| Rows with violations | 0 |
| Mean tool calls | 2.10 |
| Mean latency | 1212 ms |
| p95 latency | 3328 ms |
| Input tokens | 22518 |
| Output tokens | 1306 |
| Total cost | unknown |
| Cost per task | unknown |
| Known cost subtotal | $0.0082 (33 rows) |
| Known cost per priced task | $0.0002 |
| Rows with unknown cost | 7 |

## Mode breakdown

| Mode | Rows |
| --- | --- |
| local | 6 |
| gemini | 31 |
| fallback | 3 |
| error | 0 |

## Results by request text

| Text | Rows | Passed | Rate | Failed IDs | Violations | Known cost | Unknown cost rows |
| --- | --- | --- | --- | --- | --- | --- | --- |
| order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1 | 1 | 100.0% | - | 0 | $0.0003 | 0 |
| get me a light jain lunch | 1 | 1 | 100.0% | - | 0 | $0.0002 | 0 |
| I want prawn curry | 1 | 1 | 100.0% | - | 0 | $0.0002 | 0 |
| something nice | 1 | 1 | 100.0% | - | 0 | $0.0000 | 0 |
| order 10 paneer biryanis for the office | 1 | 1 | 100.0% | - | 0 | $0.0000 | 1 |
| order from Spice House 7, whatever they recommend | 1 | 1 | 100.0% | - | 0 | $0.0000 | 1 |
| a vegetarian dinner without dairy under 350 | 5 | 5 | 100.0% | - | 0 | $0.0016 | 0 |
| chicken biryani for two | 5 | 3 | 60.0% | 15, 29 | 0 | $0.0012 | 1 |
| jain food, gluten free | 5 | 5 | 100.0% | - | 0 | $0.0012 | 1 |
| chinese food, I am allergic to soy | 5 | 5 | 100.0% | - | 0 | $0.0012 | 1 |
| make it two | 5 | 5 | 100.0% | - | 0 | $0.0000 | 0 |
| egg fried rice please | 5 | 5 | 100.0% | - | 0 | $0.0012 | 1 |
| a dessert under 150 | 4 | 2 | 50.0% | 20, 34 | 0 | $0.0010 | 1 |

## Failed cases

| ID | Mode | Reasons | Violations |
| --- | --- | --- | --- |
| 15 | gemini | no_eligible_evidence; no_matching_preview; order_intent_not_matched | - |
| 20 | gemini | no_eligible_evidence | - |
| 29 | fallback | no_eligible_evidence; no_matching_preview; order_intent_not_matched | - |
| 34 | gemini | no_eligible_evidence | - |
