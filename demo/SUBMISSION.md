# Never Solve It Twice

**ContextCon · Challenge 02 · Agentic support**

A dashboard goes blank. Airflow reports success. Last month, waiting longer would have helped. Today, the export arrived on time in the wrong folder. How should an agent know when the old fix will fail?

Never Solve It Twice gives the support team a shared memory in Meko. An agent searches before diagnosis, tests a candidate against read-only pipeline evidence and sends a proposal for review. The next shift can reuse the approved recovery or learn a different remedy from an escalation. Every reuse links back to its source.

On December 24, the desk got 22 of 28 repeat proposals right, compared with 13 using runbooks and ten without Meko. Repeats in the full configuration averaged 28.1 seconds, 39,078 tokens and 10.2 tool steps. First occurrences averaged 38.2 seconds, 51,295 tokens and 13.1 steps. A model graded the synthetic incidents and simulated reviewer corrections. Times end at proposal. We used an existing test index, filtering out previous incidents before prompting. Old materials could still affect rank.

## See the proof

- [Watch the captioned walkthrough](Never-Solve-It-Twice.mp4). The opening follows the December 21 replay.
- [Inspect the December 24 evaluation](../eval/results/phase3/measurements.md), [review decisions](../eval/results/phase3/decisions.json) and [trace evidence for all 17 approved reuses](../eval/results/phase3/audit.md).
- [Check the original replay](../eval/results/report-full-20261221T142907/audit.md) against Meko search evidence.
- [Run the dashboard](../README.md#try-the-dashboard) without API keys and follow **Learn → Reuse → Exception**. Try the two unseen reports.
- [Inspect the architecture](../docs/architecture.md) and [evaluation method](../docs/phase-3.md).
