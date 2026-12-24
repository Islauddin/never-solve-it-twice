# Decision trace audit

Full run `full-20261224T094025-cad11ffe` · 45 synthetic incidents

Meko logged successful memory, knowledge and conversation searches for 45 tickets. All 17 approved reuses have a unique exact-text match to an earlier fix in the same run. 9 came from another agent, 6 from a simulated reviewer correction and 2 from the same agent.

11 approved fixes appeared below the first three memory hits. Rank is the original position among all returned memories, including automatically extracted observations. The trace shows retrieval. The stored citation and review establish approved reuse.

## Effort to reach a proposal

| Configuration | Group | Correct | Mean time | Median time | Tokens | Steps | Model calls | Model USD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| full | first | 6/10 | 38.2 s | 38.1 s | 51,295 | 13.1 | 6.4 | 0.00540 |
| full | repeat | 22/28 | 28.1 s | 25.5 s | 39,078 | 10.2 | 5.6 | 0.00407 |
| kb | first | 6/10 | 39.0 s | 36.0 s | 52,364 | 14.1 | 6.6 | 0.00529 |
| kb | repeat | 13/28 | 36.8 s | 32.3 s | 50,010 | 13.3 | 6.8 | 0.00460 |
| none | first | 4/10 | 37.1 s | 33.7 s | 59,040 | 17.5 | 7.8 | 0.00549 |
| none | repeat | 10/28 | 57.2 s | 30.8 s | 56,054 | 16.4 | 7.9 | 0.00480 |

Values are per ticket. Costs use recorded model rates and exclude the judge. Time excludes reviewer work and delivery. First and repeat groups differ in composition. Routing and context differ across configurations. Look-alikes are excluded from this table.

## Approved reuses

| Source | Fix | Ticket | Origin | Rank |
|---|---|---|---|---:|
| T-003 | Ecad11ffe-003 | T-012 | other | 8 |
| T-005 | Ecad11ffe-005 | T-014 | other | 3 |
| T-007 | Ecad11ffe-007 | T-018 | correction | 23 |
| T-009 | Ecad11ffe-009 | T-019 | other | 3 |
| T-010 | Ecad11ffe-010 | T-020 | other | 2 |
| T-003 | Ecad11ffe-003 | T-023 | same | 6 |
| T-005 | Ecad11ffe-005 | T-025 | other | 20 |
| T-006 | Ecad11ffe-006 | T-028 | correction | 3 |
| T-007 | Ecad11ffe-007 | T-029 | correction | 7 |
| T-009 | Ecad11ffe-009 | T-030 | other | 1 |
| T-010 | Ecad11ffe-010 | T-031 | same | 1 |
| T-022 | Ecad11ffe-022 | T-035 | correction | 14 |
| T-004 | Ecad11ffe-004 | T-036 | correction | 22 |
| T-010 | Ecad11ffe-010 | T-039 | other | 4 |
| T-009 | Ecad11ffe-009 | T-041 | other | 4 |
| T-007 | Ecad11ffe-007 | T-043 | correction | 22 |
| T-005 | Ecad11ffe-005 | T-045 | other | 8 |

The origin column uses `other` for another agent, `same` for the same agent and `correction` for a simulated reviewer. The original run did not capture the full final model prompt.

[Trace projection](traces.json) · [Benchmark rows](results.csv)
