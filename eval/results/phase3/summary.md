# Results: full-20261224T094025-cad11ffe

Runs: `full-20261224T094025-cad11ffe`, `kb-20261224T090700-6845809f`, `none-20261224T082659-6efecb76`
Tickets: 45 (first 10, repeat 28, near-miss 7)

## Headline: repeat tickets

| | Meko memory against runbooks only | Meko memory against no Meko |
|---|---|---|
| Correct fixes | 22/28 against 13/28 | 22/28 against 10/28 |
| Tool steps | -24% | -38% |
| LLM calls | -18% | -29% |
| Tokens | -22% | -30% |
| Wall time | -24% | -51% |
| Cost per ticket | -11% | -15% |
| Cost per correct fix | -48% | -61% |

Within the Meko arm, repeats against first-time: tool steps -22%, tokens -24%.

## By ticket kind and arm

| kind      | arm   |   tickets |   correct |   steps |   llm_calls |   tokens_k |   seconds |   llm_s |   meko_s |   cost_mUSD |   cost_per_correct_mUSD |
|:----------|:------|----------:|----------:|--------:|------------:|-----------:|----------:|--------:|---------:|------------:|------------------------:|
| first     | full  |        10 |         6 |    13.1 |         6.4 |       51.3 |      38.2 |    35.4 |      2.8 |         5.4 |                     9   |
| first     | kb    |        10 |         6 |    14.1 |         6.6 |       52.4 |      39   |    34.6 |      4.4 |         5.3 |                     8.8 |
| first     | none  |        10 |         4 |    17.5 |         7.8 |       59   |      37.1 |    37   |      0   |         5.5 |                    13.7 |
| repeat    | full  |        28 |        22 |    10.2 |         5.6 |       39.1 |      28.1 |    25   |      3.1 |         4.1 |                     5.2 |
| repeat    | kb    |        28 |        13 |    13.3 |         6.8 |       50   |      36.8 |    30.4 |      6.5 |         4.6 |                     9.9 |
| repeat    | none  |        28 |        10 |    16.4 |         7.9 |       56.1 |      57.2 |    57.2 |      0   |         4.8 |                    13.4 |
| near-miss | full  |         7 |         6 |     9.9 |         5.1 |       36.7 |      27   |    24   |      2.9 |         4.1 |                     4.8 |
| near-miss | kb    |         7 |         5 |    11.4 |         5.7 |       41   |      28.9 |    27   |      1.9 |         4.4 |                     6.2 |
| near-miss | none  |         7 |         4 |    15.4 |         6.7 |       47.9 |      28.8 |    28.8 |      0   |         4.6 |                     8.1 |

## Time to proposal

| arm   | kind      |   median seconds |   p95 seconds |
|:------|:----------|-----------------:|--------------:|
| full  | first     |            38.1  |         57.8  |
| full  | near-miss |            24.19 |         40.82 |
| full  | repeat    |            25.5  |         43.07 |
| kb    | first     |            35.98 |         58.63 |
| kb    | near-miss |            32.05 |         36.47 |
| kb    | repeat    |            32.25 |         66.36 |
| none  | first     |            33.71 |         54.9  |
| none  | near-miss |            28.85 |         35.88 |
| none  | repeat    |            30.77 |         39.37 |

Timing excludes review and delivery. Costs are estimated model charges before evaluation judging.

## Fix citations in the Meko arm

17 approved reuses from 20 proposals citing a fix. 9 came from another agent, 6 from simulated reviewer corrections and 2 from the same agent.

| ticket_id   | family            | kind   | agent_id    | reused_fix_id   | reused_from_agent   | decision   |   fix_correct |   wrong_reuse |
|:------------|:------------------|:-------|:------------|:----------------|:--------------------|:-----------|--------------:|--------------:|
| T-007       | stale_report      | first  | resolver_us | Ecad11ffe-004   | human               | escalated  |             0 |             1 |
| T-011       | timezone_cutoff   | first  | specialist  | Ecad11ffe-007   | human               | escalated  |             0 |             1 |
| T-012       | credential_expiry | repeat | resolver_us | Ecad11ffe-003   | resolver_eu         | approved   |             1 |             0 |
| T-014       | type_cast         | repeat | resolver_us | Ecad11ffe-005   | specialist          | approved   |             1 |             0 |
| T-015       | duplicate_load    | repeat | resolver_eu | Ecad11ffe-004   | human               | escalated  |             0 |             0 |
| T-018       | stale_report      | repeat | resolver_eu | Ecad11ffe-007   | human               | approved   |             1 |             0 |
| T-019       | rate_limit        | repeat | resolver_eu | Ecad11ffe-009   | specialist          | approved   |             1 |             0 |
| T-020       | dq_null_spike     | repeat | resolver_us | Ecad11ffe-010   | resolver_eu         | approved   |             1 |             0 |
| T-023       | credential_expiry | repeat | resolver_eu | Ecad11ffe-003   | resolver_eu         | approved   |             1 |             0 |
| T-025       | type_cast         | repeat | resolver_eu | Ecad11ffe-005   | specialist          | approved   |             1 |             0 |
| T-028       | extract_timeout   | repeat | resolver_eu | Ecad11ffe-006   | human               | approved   |             1 |             0 |
| T-029       | stale_report      | repeat | resolver_us | Ecad11ffe-007   | human               | approved   |             1 |             0 |
| T-030       | rate_limit        | repeat | resolver_us | Ecad11ffe-009   | specialist          | approved   |             1 |             0 |
| T-031       | dq_null_spike     | repeat | resolver_eu | Ecad11ffe-010   | resolver_eu         | approved   |             1 |             0 |
| T-035       | timezone_cutoff   | repeat | resolver_us | Ecad11ffe-022   | human               | approved   |             1 |             0 |
| T-036       | duplicate_load    | repeat | resolver_eu | Ecad11ffe-004   | human               | approved   |             1 |             0 |
| T-039       | dq_null_spike     | repeat | resolver_us | Ecad11ffe-010   | resolver_eu         | approved   |             1 |             0 |
| T-041       | rate_limit        | repeat | resolver_eu | Ecad11ffe-009   | specialist          | approved   |             1 |             0 |
| T-043       | stale_report      | repeat | resolver_eu | Ecad11ffe-007   | human               | approved   |             1 |             0 |
| T-045       | type_cast         | repeat | resolver_us | Ecad11ffe-005   | specialist          | approved   |             1 |             0 |

![Effort per ticket](effort_first_vs_repeat.png)

![Correct fixes](correct_by_kind.png)

![Tool steps per ticket](steps_by_ticket.png)
