# Results: full-20261221T104150

Runs: `full-20261221T104150`, `kb-20261221T103602`, `none-20261221T103016`
Tickets: 10 (first 4, repeat 5, near-miss 1)

## Headline: repeat tickets

| | Meko memory against runbooks only | Meko memory against no Meko |
|---|---|---|
| Correct fixes | 5/5 against 3/5 | 5/5 against 2/5 |
| Tool steps | -45% | -55% |
| LLM calls | -30% | -44% |
| Tokens | -17% | -30% |
| Wall time | +6% | +6% |
| Cost per ticket | +15% | +13% |
| Cost per correct fix | -31% | -55% |

Within the Meko arm, repeats against first-time: tool steps -35%, tokens -21%.

## By ticket kind and arm

| kind      | arm   |   tickets |   correct |   steps |   llm_calls |   tokens_k |   seconds |   llm_s |   meko_s |   cost_mUSD |   cost_per_correct_mUSD |
|:----------|:------|----------:|----------:|--------:|------------:|-----------:|----------:|--------:|---------:|------------:|------------------------:|
| first     | full  |         4 |         1 |    12.2 |         6.2 |       50.4 |      32.1 |    30.3 |      1.8 |         5   |                    20.2 |
| first     | kb    |         4 |         3 |    13.2 |         6.2 |       46.1 |      30.9 |    29.2 |      1.7 |         4.6 |                     6.2 |
| first     | none  |         4 |         1 |    16.2 |         8   |       61.4 |      31.5 |    31.5 |      0   |         5.1 |                    20.4 |
| repeat    | full  |         5 |         5 |     8   |         4.6 |       39.8 |      29.5 |    27   |      2.5 |         4.9 |                     4.9 |
| repeat    | kb    |         5 |         3 |    14.6 |         6.6 |       47.7 |      27.9 |    25.9 |      2   |         4.3 |                     7.1 |
| repeat    | none  |         5 |         2 |    17.8 |         8.2 |       57.1 |      27.7 |    27.7 |      0   |         4.4 |                    10.9 |
| near-miss | full  |         1 |         1 |     6   |         3   |       25.8 |      25.6 |    22.7 |      2.9 |         4.2 |                     4.2 |
| near-miss | kb    |         1 |         1 |    15   |         6   |       45.7 |      34.4 |    32.6 |      1.8 |         5.1 |                     5.1 |
| near-miss | none  |         1 |         0 |    16   |         6   |       44   |      38   |    37.9 |      0   |         5.6 |                   nan   |

## Reused fixes in the Meko arm (5 learned by another agent)

| ticket_id   | family         | kind   | agent_id    | reused_fix_id   | reused_from_agent   |   cross_agent |   fix_correct |   wrong_reuse |
|:------------|:---------------|:-------|:------------|:----------------|:--------------------|--------------:|--------------:|--------------:|
| T-007       | stale_report   | first  | resolver_us | FIX-004         | human               |             1 |             0 |             1 |
| T-008       | schema_drift   | repeat | resolver_us | FIX-001         | specialist          |             1 |             1 |             0 |
| T-013       | late_file      | repeat | resolver_eu | FIX-002         | human               |             1 |             1 |             0 |
| T-015       | duplicate_load | repeat | resolver_eu | FIX-004         | human               |             1 |             1 |             0 |
| T-016       | schema_drift   | repeat | specialist  | FIX-001         | specialist          |             0 |             1 |             0 |
| T-018       | stale_report   | repeat | resolver_eu | FIX-007         | human               |             1 |             1 |             0 |

![Effort per ticket](effort_first_vs_repeat.png)

![Correct fixes](correct_by_kind.png)

![Tool steps per ticket](steps_by_ticket.png)
