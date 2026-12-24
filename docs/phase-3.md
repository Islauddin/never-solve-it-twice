# Evaluation and demo guide

## December 24 results

The [scorecard](../eval/results/phase3/measurements.md) includes all three configurations. The full desk got 34 of 45 proposals right overall, runbooks got 24 and the no-Meko baseline got 18. Estimated model and judge charges across all arms were $0.73431. Meko charges are outside that estimate. No user work time was measured.

The full desk averaged 26.5% less proposal time, 23.8% fewer tokens, 22.3% fewer steps and 24.6% lower estimated model cost on repeats than on first encounters. The ticket groups are different. On the same repeats, the full desk took 23.7% less time on average than runbooks and got nine more proposals right. The model-call sequence for baseline T-034 measured 785 seconds. We kept the outlier and report medians and 95th percentiles.

Meko returned an internal server error on new datapack creation through MCP and REST. The runbook and memory arms used the existing ten-ticket test index after all nine indexed document checksums matched local files. The memory arm used [a filtered client](../eval/scoped.py). No old fixes, conversation text or automatic observations entered the prompts. Old memories could still affect rank, and the returned search quality describes the original results. The comparison measures complete configurations. It cannot isolate the effect of memory alone.

The US resolver reused the T-005 specialist fix on T-014 in five steps. T-018 reused a simulated correction from T-007. Review declined three invalid or incorrect citations on T-007, T-011 and T-016. The inventory shortcut fell back to the specialist on T-013, T-024 and T-044. None of those three earned reuse credit. On T-033 the desk withheld all three late remedies and correctly diagnosed the path problem. See the [decision records](../eval/results/phase3/decisions.json). The first diagnosis on the misfiled case and the faster repeat on T-024 in the opening demo refer to the earlier replay.

To inspect the new results in the dashboard, choose **Benchmark → Phase 3 measurements**. Review the individual handoffs, withheld IDs and search durations. The database stays local. `python eval/scorecard.py --database .desk/phase3/store.db` rebuilds the public scorecard from the completed comparison.

## Reproduce the recorded handoff

Run `python -m streamlit run app/dashboard.py` from the project root. The [captioned demo](../demo/Never-Solve-It-Twice.mp4) follows the December 21 replay. At T-024, expand the recorded searches. The fifth memory in a set of 25 exactly matched the specialist’s FIX-002. The US resolver cited it and the simulated reviewer approved reuse. At T-033, the sixth memory also matched FIX-002. The evidence showed that the file arrived on time under another path, so the resolver proposed a different remedy.

To see the correction workflow, open [T-007](http://localhost:8501/?ticket=T-007) and [T-018](http://localhost:8501/?ticket=T-018) in separate tabs of the local app. The T-007 escalation produced a simulated reviewer correction. T-018 retrieved it at rank 12. Production reviewers enter their own corrections in Live desk.

## What the trace proves

[The audit](../eval/results/report-full-20261221T142907/audit.md) covers the original 45 tickets. The export reads Meko’s recorded conversation turns, compares complete returned memory text with earlier local reviewed fixes, and retains ranks, scores, search status and ticket IDs. It leaves out account identifiers, access keys and raw conversation text. The review history establishes which citation was approved. A returned memory alone earns no credit. The historical run did not retain the entire final prompt.

The 22 approved reuses comprise eight transfers between agents, thirteen simulated corrections and one reuse by the same agent. All three searches succeeded on every ticket. A strategy that considered only the first three memory hits would have omitted 16 of the 22 cited fixes.

Recompute the report with `python eval/audit.py`. On the original machine with the run database and its Meko key, `python eval/traces.py` refreshes the trace projection using GET requests. The portable ZIP includes the projection and a redacted replay file so judges can inspect the handoffs offline.

## Two unseen reports

The [first retrieval check](../eval/results/inventory-probe-before.json) returned 25 memories per report. No inventory source passed verification. Older hits omitted the application run identifier. The compatibility check now requires one unique match for the returned memory ID, fix ID and selected datapack, verifies the recorded review, and checks the source ticket, family, author, text and any supplied identifiers. Conflicting or ambiguous records are excluded.

The [repeat check](../eval/results/inventory-probe.json) used the same two queries against the earlier unpromoted December 21 datapack. H-001 retrieved the late source at rank 16. H-002 retrieved the late source at rank 15 and the folder exception at rank 25. Five read-only simulator calls on each report established which condition fit. The source conditions were reconstructed for this check only. Neither report received a model grade. They are excluded from the 45-ticket benchmark.

The replay of these saved results is free. Running `python eval/probe.py` again uses two Meko searches and requires access to the original unpromoted datapack.

## Changes being measured

- Triage now returns up to three plausible candidates. The resolver gets only the relevant checks. Broad retrieval still lets a lower-ranked fix qualify.
- The inventory path compares the new export, schedule, skipped tasks, missing partition and object path with reviewed conditions. A verified repeat can use a single model request to adapt the source. The specialist takes over if confidence or the citation fails.
- If the first search misses an applicable, locally recorded inventory condition, the desk makes one targeted memory search with the observed evidence. The same eligibility checks apply. The two practice reports demonstrate why this matters. They do not measure how often the second search will help.
- The runner fingerprints the model, prices, code and data in the working tree. Reports reject incomplete trios, different ticket orders and mismatched configurations. Median and 95th percentile proposal times appear alongside mean effort.

## Run a new comparison

These commands require configured API keys and incur charges. The first command creates a Meko datapack and uploads nine synthetic documents. Use a new database for each comparison. The threshold applies between tickets and may be exceeded by the final ticket. It counts estimated model and judge charges based on returned usage.

```bash
python eval/run.py --database .desk/new/store.db --arms none,kb,full --tickets all --budget-usd 1.25
python eval/report.py --database .desk/new/store.db
```

Use `--runs` with the exact comma-separated run IDs when the store contains multiple comparisons. The report includes a machine-readable configuration manifest. Use `--tickets demo` for the shorter inventory sequence in its own database. Do not pool it with the full comparison.

If provisioning is unavailable, the optional `eval/scoped.py` runner can use a designated existing test index after the baseline and runbook arms finish. It writes new conversations, memories and artifacts to that index. It requires explicit permission to write there. It filters out prior fixes, observations and conversation text before prompting. Old results can still occupy search positions. Disclose this difference from a fresh run. No evaluation datapack needs to be deleted.

## Package the project

Run `python eval/package.py` to build `work/Never-Solve-It-Twice.zip` from an allowlist. It includes the offline replay, demo, source, tests and synthetic fixtures. The raw account database and local configuration stay outside the package. Extract the archive before running the dashboard.
