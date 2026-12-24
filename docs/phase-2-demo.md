# Show how a second agent decides whether a fix applies

Start in the repository root with `python -m streamlit run app/dashboard.py`. The 45 benchmark incidents and the two practice reports are synthetic. All pipeline tools are read-only. Agents propose actions for review.

## Rehearse without API keys

1. In **Ticket replay**, open **Learn**. T-002 has a green Airflow run but no inventory for October 31. Open the recorded evidence. The specialist identified a skipped sensor and the simulated reviewer approved FIX-002.
2. Select **Reuse**, then **Read the source fix**. The US resolver cited the specialist’s fix on T-024. Compare the tool steps, time and correctness across the three configurations.
3. Select **Exception**. The December 7 export landed at 08:19 UTC in a directory missing the `dt=` prefix. The watched path was still empty at 11:00 UTC. The EU resolver ruled out FIX-002. The retrieval band was high even though the old fix would fail.
4. Try each new report under **Try A** and **Try B**. Predict whether the late-file condition passes and inspect the evidence. These exercises run the current simulator locally. They have no saved model score or live search result.
5. **Benchmark** opens on the December 24 run ([measurements](../eval/results/phase3/measurements.md)).
   - Switch to the December 21 run to filter repeats, incidents without a dedicated runbook and look-alikes ([report](../eval/results/report-full-20261221T142907/summary.md)). That report predates the new inventory checks.
   - Both views count model reviews and simulated corrections separately from agent-to-agent transfers.

## Demonstrate live learning

Set `MEKO_API_KEY` and `ANTHROPIC_API_KEY` in the local `.env`. Run the app locally with trusted reviewers. Anyone with access to the live controls can use the configured account.

Without a free datapack slot, use the approval page instead: `python -m streamlit run app/approve.py`. On an existing evaluation datapack, run the unseen tickets L-001 to L-003 from the end of the ticket list. [docs/phase-3.md](phase-3.md#three-unseen-tickets-for-a-live-demo) has their rehearsal results.

**Live desk** lists only demo datapacks created by this dashboard. Creating one requires an available Meko datapack slot and uploads the nine project documents. No source tickets or answers are seeded. If indexing is interrupted, reopen the view and use **Resume setup**. The dashboard records demo history in `.desk/live.db`. Keep that file for future sessions so the desk can authenticate the sources returned by Meko.

Run the agents for each ticket, inspect the evidence and review the proposed recovery. Each run can incur model and Meko costs. The following is a test sequence. Record what actually happens.

| Ticket | What to verify |
|---|---|
| T-002 | The specialist has no earlier inventory fix. Inspect the proposed lesson and the condition that will be attached on approval. Record the new LIVE fix ID. |
| T-024 | Check whether Meko returned that exact ID. A verified match should show the US resolver and the specialist’s source ticket. Approval increments the existing fix’s reuse count. |
| T-033 | If Meko returned the late fix, check that it was excluded. Review the path discrepancy. Approve a correct new plan or record a real correction, including who owns the export path and how to verify recovery. |
| H-001 | The EU resolver should find the reviewed late-file source. Check the new date and actual arrival in the proposed actions. |
| H-002 | The US resolver should find the folder exception. Confirm that the plan addresses the path and avoids extending the wait. |

For each decision distinguish returned, shown, cited and approved. An unavailable or ineligible source sends the case to investigation. A live miss is a result worth recording. Report real latency and token counts from the live run separately from the historical comparisons.

## Inspect Meko Self-learning

Select the same demo datapack under **Self-learning**. Load recent searches and inspect a weak query and its reason. When Meko has open items, select one and load its shortfalls. After a reviewed memory is available, **Replay with Meko** requests verification. This can create a test prompt and consume search quota. The dashboard keeps results in the current session, scoped to the datapack and search. Historical datapacks have read-only controls.

Record the returned outcome, including unchanged, worse, no baseline, indexing or skipped verification. A search can improve while an incident still gets the wrong proposal. Score the two unseen reports separately. Access and replay requirements are described in [Meko Self-learning](https://docs.mekodata.ai/concepts/how-meko-learns/self-learning/) and the [MCP reference](https://docs.mekodata.ai/reference/mcp-server/).
