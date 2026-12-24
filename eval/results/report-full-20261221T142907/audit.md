# Decision trace audit

Full run `full-20261221T142907` · 45 synthetic incidents

Meko logged successful memory, knowledge and conversation searches for 45 tickets. All 22 approved reuses have a unique exact-text match to an earlier fix in the same run. 8 came from another agent, 13 from a simulated reviewer correction and 1 from the same agent.

16 approved fixes appeared below the first three memory hits. Rank is the original position among all returned memories, including automatically extracted observations. The trace shows retrieval. The stored citation and review establish approved reuse.

## Effort to reach a proposal

| Configuration | Group | Correct | Mean time | Median time | Tokens | Steps | Model calls | Model USD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| full | first | 5/10 | 45.7 s | 44.2 s | 69,131 | 15.8 | 6.9 | 0.00686 |
| full | repeat | 23/28 | 37.0 s | 34.4 s | 43,724 | 9.0 | 5.3 | 0.00498 |
| kb | first | 4/10 | 34.8 s | 33.6 s | 47,672 | 14.1 | 6.1 | 0.00522 |
| kb | repeat | 13/28 | 30.1 s | 27.7 s | 45,169 | 12.8 | 6.3 | 0.00445 |
| none | first | 4/10 | 32.2 s | 32.0 s | 56,568 | 16.4 | 7.7 | 0.00504 |
| none | repeat | 7/28 | 30.6 s | 30.9 s | 60,720 | 16.5 | 8.1 | 0.00489 |

Values are per ticket. Costs use recorded model rates and exclude the judge. Time excludes reviewer work and delivery. First and repeat groups differ in composition. Routing and context differ across configurations. Look-alikes are excluded from this table.

## Approved reuses

| Source | Fix | Ticket | Origin | Rank |
|---|---|---|---|---:|
| T-001 | FIX-001 | T-008 | same | 9 |
| T-002 | FIX-002 | T-013 | other | 8 |
| T-004 | FIX-004 | T-015 | other | 9 |
| T-001 | FIX-001 | T-016 | other | 1 |
| T-006 | FIX-006 | T-017 | correction | 25 |
| T-007 | FIX-007 | T-018 | correction | 12 |
| T-009 | FIX-009 | T-019 | correction | 5 |
| T-010 | FIX-010 | T-020 | correction | 1 |
| T-012 | FIX-012 | T-023 | correction | 6 |
| T-002 | FIX-002 | T-024 | other | 5 |
| T-005 | FIX-005 | T-025 | other | 16 |
| T-006 | FIX-006 | T-028 | correction | 3 |
| T-007 | FIX-007 | T-029 | correction | 4 |
| T-009 | FIX-009 | T-030 | correction | 1 |
| T-010 | FIX-010 | T-031 | correction | 2 |
| T-001 | FIX-001 | T-034 | other | 20 |
| T-022 | FIX-022 | T-035 | correction | 9 |
| T-010 | FIX-010 | T-039 | correction | 3 |
| T-009 | FIX-009 | T-041 | correction | 10 |
| T-007 | FIX-007 | T-043 | correction | 16 |
| T-002 | FIX-002 | T-044 | other | 9 |
| T-005 | FIX-005 | T-045 | other | 14 |

The origin column uses `other` for another agent, `same` for the same agent and `correction` for a simulated reviewer. The original run did not capture the full final model prompt.

[Trace projection](traces.json) · [Benchmark rows](results.csv)
