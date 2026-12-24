# Phase 3 measurements

This scorecard covers only the completed runs listed below. It does not borrow results from another evaluation. The Meko arm used an existing test index with current-run fix filtering. Earlier material could occupy search positions. Conversations and observations were withheld.

| Configuration | Tickets | Correct | Mean s | Median s | P95 s | Tokens | Steps | Calls | Model USD |
|---|---|---|---|---|---|---|---|---|---|
| No Meko | First occurrence | 4/10 | 37.1 | 33.7 | 54.9 | 59040 | 17.5 | 7.8 | 0.00549 |
| No Meko | Repeat | 10/28 | 57.2 | 30.8 | 39.4 | 56054 | 16.4 | 7.9 | 0.0048 |
| No Meko | Look-alike | 4/7 | 28.8 | 28.9 | 35.9 | 47865 | 15.4 | 6.7 | 0.00461 |
| Runbooks | First occurrence | 6/10 | 39.0 | 36.0 | 58.6 | 52364 | 14.1 | 6.6 | 0.00529 |
| Runbooks | Repeat | 13/28 | 36.8 | 32.3 | 66.4 | 50010 | 13.3 | 6.8 | 0.0046 |
| Runbooks | Look-alike | 5/7 | 28.9 | 32.0 | 36.5 | 41048 | 11.4 | 5.7 | 0.00439 |
| Meko memory | First occurrence | 6/10 | 38.2 | 38.1 | 57.8 | 51295 | 13.1 | 6.4 | 0.0054 |
| Meko memory | Repeat | 22/28 | 28.1 | 25.5 | 43.1 | 39078 | 10.2 | 5.6 | 0.00407 |
| Meko memory | Look-alike | 6/7 | 27.0 | 24.2 | 40.8 | 36708 | 9.9 | 5.1 | 0.0041 |

Time ends at proposal. Steps, tokens, calls and estimated model charges are means per ticket. P95 uses linear interpolation. A model reviewed the synthetic proposals.

Total estimated cost including the judge was $0.73431.

- No Meko · `none-20261224T082659-6efecb76`
- Runbooks · `kb-20261224T090700-6845809f`
- Meko memory · `full-20261224T094025-cad11ffe`

[Measured rows](measured.csv) · [Configuration and metrics](scorecard.json)
