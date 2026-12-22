# Results: full-20261221T142907

Runs: `full-20261221T142907`, `kb-20261221T114744`, `none-20261221T112140`
Tickets: 45 (first 10, repeat 28, near-miss 7)

## Headline: repeat tickets

| | Meko memory against runbooks only | Meko memory against no Meko |
|---|---|---|
| Correct fixes | 23/28 against 13/28 | 23/28 against 7/28 |
| Tool steps | -30% | -46% |
| LLM calls | -15% | -34% |
| Tokens | -3% | -28% |
| Wall time | +23% | +21% |
| Cost per ticket | +12% | +2% |
| Cost per correct fix | -37% | -69% |

Within the Meko arm, repeats against first-time: tool steps -43%, tokens -37%.

## By ticket kind and arm

| kind      | arm   |   tickets |   correct |   steps |   llm_calls |   tokens_k |   seconds |   llm_s |   meko_s |   cost_mUSD |   cost_per_correct_mUSD |
|:----------|:------|----------:|----------:|--------:|------------:|-----------:|----------:|--------:|---------:|------------:|------------------------:|
| first     | full  |        10 |         5 |    15.8 |         6.9 |       69.1 |      45.7 |    42   |      3.7 |         6.9 |                    13.7 |
| first     | kb    |        10 |         4 |    14.1 |         6.1 |       47.7 |      34.8 |    33   |      1.8 |         5.2 |                    13   |
| first     | none  |        10 |         4 |    16.4 |         7.7 |       56.6 |      32.2 |    32.2 |      0   |         5   |                    12.6 |
| repeat    | full  |        28 |        23 |     9   |         5.3 |       43.7 |      37   |    30.6 |      6.4 |         5   |                     6.1 |
| repeat    | kb    |        28 |        13 |    12.8 |         6.3 |       45.2 |      30.1 |    28.2 |      1.9 |         4.4 |                     9.6 |
| repeat    | none  |        28 |         7 |    16.5 |         8.1 |       60.7 |      30.6 |    30.6 |      0   |         4.9 |                    19.6 |
| near-miss | full  |         7 |         5 |    11.9 |         6.3 |       58.2 |      44.1 |    40.3 |      3.8 |         6.7 |                     9.4 |
| near-miss | kb    |         7 |         5 |    11.7 |         5.7 |       42.8 |      32.4 |    30.2 |      2.3 |         4.7 |                     6.6 |
| near-miss | none  |         7 |         3 |    14.3 |         6.1 |       41.3 |      26.1 |    26.1 |      0   |         4.2 |                     9.8 |

## Reused fixes in the Meko arm (24 learned by another agent)

| ticket_id   | family            | kind   | agent_id    | reused_fix_id   | reused_from_agent   |   cross_agent |   fix_correct |   wrong_reuse |
|:------------|:------------------|:-------|:------------|:----------------|:--------------------|--------------:|--------------:|--------------:|
| T-007       | stale_report      | first  | specialist  | FIX-004         | specialist          |             0 |             0 |             1 |
| T-008       | schema_drift      | repeat | specialist  | FIX-001         | specialist          |             0 |             1 |             0 |
| T-013       | late_file         | repeat | resolver_eu | FIX-002         | specialist          |             1 |             1 |             0 |
| T-014       | type_cast         | repeat | resolver_us | FIX-005         | specialist          |             1 |             0 |             0 |
| T-015       | duplicate_load    | repeat | resolver_eu | FIX-004         | specialist          |             1 |             1 |             0 |
| T-016       | schema_drift      | repeat | resolver_eu | FIX-001         | specialist          |             1 |             1 |             0 |
| T-017       | extract_timeout   | repeat | specialist  | FIX-006         | human               |             1 |             1 |             0 |
| T-018       | stale_report      | repeat | resolver_eu | FIX-007         | human               |             1 |             1 |             0 |
| T-019       | rate_limit        | repeat | resolver_eu | FIX-009         | human               |             1 |             1 |             0 |
| T-020       | dq_null_spike     | repeat | resolver_us | FIX-010         | human               |             1 |             1 |             0 |
| T-022       | timezone_cutoff   | repeat | resolver_eu | FIX-011         | human               |             1 |             0 |             0 |
| T-023       | credential_expiry | repeat | resolver_eu | FIX-012         | human               |             1 |             1 |             0 |
| T-024       | late_file         | repeat | resolver_us | FIX-002         | specialist          |             1 |             1 |             0 |
| T-025       | type_cast         | repeat | resolver_eu | FIX-005         | specialist          |             1 |             1 |             0 |
| T-028       | extract_timeout   | repeat | specialist  | FIX-006         | human               |             1 |             1 |             0 |
| T-029       | stale_report      | repeat | resolver_us | FIX-007         | human               |             1 |             1 |             0 |
| T-030       | rate_limit        | repeat | resolver_us | FIX-009         | human               |             1 |             1 |             0 |
| T-031       | dq_null_spike     | repeat | resolver_eu | FIX-010         | human               |             1 |             1 |             0 |
| T-034       | schema_drift      | repeat | resolver_us | FIX-001         | specialist          |             1 |             1 |             0 |
| T-035       | timezone_cutoff   | repeat | resolver_us | FIX-022         | human               |             1 |             1 |             0 |
| T-036       | duplicate_load    | repeat | resolver_eu | FIX-004         | specialist          |             1 |             0 |             0 |
| T-039       | dq_null_spike     | repeat | resolver_us | FIX-010         | human               |             1 |             1 |             0 |
| T-041       | rate_limit        | repeat | resolver_eu | FIX-009         | human               |             1 |             1 |             0 |
| T-043       | stale_report      | repeat | resolver_eu | FIX-007         | human               |             1 |             1 |             0 |
| T-044       | late_file         | repeat | resolver_us | FIX-002         | specialist          |             1 |             1 |             0 |
| T-045       | type_cast         | repeat | resolver_us | FIX-005         | specialist          |             1 |             1 |             0 |

![Effort per ticket](effort_first_vs_repeat.png)

![Correct fixes](correct_by_kind.png)

![Tool steps per ticket](steps_by_ticket.png)
