# Architecture — Never Solve It Twice

A multi-agent support desk for data-pipeline incidents in a fictional ERP (SQL Server) → GCS → BigQuery pipeline. Agents search Meko before they work a ticket. A fix enters shared memory only after a reviewer approves it, or when a person supplies the right one. Every repeat incident is measured against its first occurrence.

Status: built and evaluated (December 2026). Results are in the [README](../README.md#results); this document covers the design, how Meko is used, the evaluation method, and what the spikes and runs taught us (§8).

## 1. Design principles

1. **Search before solving.** The first thing every ticket does is one Meko search. The orchestrator code makes the call, not the model, so it can't be skipped.
2. **Nothing unapproved reaches shared memory.** Meko memory is visible to every agent as soon as it's written, so proposals wait in a local store until a reviewer decides. Only then does Meko get a memory (a new approved fix, or the person's fix), the RCA report and the conversation turn.
3. **Every reuse is attributable.** Before triage, a fix must match a Meko search hit and a reviewed local record in the same datapack. We match the source run, ticket, author, family, memory ID and exact text. The desk excludes ambiguous IDs, promoted fixes and fixes from the current ticket. The final handler can only cite an eligible fix supplied in full to that handler. A failed check blocks approval.
4. **Compare the same tickets.** All arms share the model, effort settings, tools and ticket order. Context and routing differ. The historical reports predate the stricter source checks and simulator repairs.

## 2. Components

```
data/tickets/tickets.jsonl ──► orchestrator ──► Meko context_search ──► triage
                                                                          │
                              ┌───────────── a saved fix in triage's family or marked as applying
                              ▼                                           │ none
                  resolver_eu | resolver_us  ──fix doesn't apply──►  specialist, or the resolver
                  (checks the fix, 8 steps)                           (full diagnosis)
                              │        (both use the simulated pipeline tools)     │
                              └────────────────────► proposal ◄────────────────────┘
                                                        │
                                              store (SQLite): pending
                                                        │
                                   reviewer: approval page, or the judge in evaluations
                                                        │
                                curator ──► Meko: memory_add (new approved fix, or the person's fix),
                                                  artifact_put (RCA report), conversation_add_message,
                                                  track_token_usage
```

| Component | Kind | Role |
|---|---|---|
| `orchestrator` | code ([orchestrator.py](../orchestrator.py)) | Runs the ticket, checks sources, records the decision and delegates delivery to [writeback.py](../writeback.py) |
| `triage` | LLM | Classifies the ticket, sees eligible fixes in short form and proposes a route |
| `resolver_eu`, `resolver_us` | LLM + tools | Two shifts of the same resolver. Diagnoses with the simulated pipeline tools (14-step budget, 8 when checking a known fix) and proposes a fix, citing any reused `fix_id`. Tickets go to a shift by their timestamp, so repeats often land on the *other* resolver: the cross-agent reuse the challenge asks for |
| `specialist` | LLM + tools | Novel tickets, and known-fix checks that came back negative: a 20-step budget and higher effort. Escalates when the policy requires it |
| reviewer | Streamlit page ([app/approve.py](../app/approve.py)) | Approve the proposal, reject it and give the right fix, or record what another team did after an escalation. In evaluations a judge model stands in (§6) |
| curator | code (`Desk.decide`) | Turns a decision into Meko writes. A correct reuse is counted locally (`fixes.times_reused`), not written again: `memory_add` never de-duplicates |
| store | SQLite ([store.py](../store.py)), `eval/results/store.db` | Runs, proposals, decisions, learned fixes, metrics and delivery progress (§5) |
| simulated pipeline | code ([pipeline_sim.py](../pipeline_sim.py)) | 15 read-only tools (`get_dag_run`, `get_task_log`, `get_dag_config`, `get_job_error`, `get_table_schema`, `read_gcs_object`, `get_source_columns`, `sample_values`, `get_partition_stats`, `list_gcs_objects`, `get_quota_usage`, `get_dq_results`, `get_credential_status`, `get_connection_status`, `get_erp_job_history`). They answer from `data/fixtures/world.json`, with the ticket's incident overrides from `incidents.json`; the contract is in [data/README.md](../data/README.md). Each call counts as a tool step. A first-time diagnosis has to explore; a reused fix only needs confirming |

## 3. Ticket flow

### Inventory evidence and exceptions

The full desk runs [inventory checks](../inventory.py) after Meko search for visible inventory or stock symptoms. The checker gets the subject, body, creation timestamp and the simulator's read-only interface. It matches a successful ERP export to a date mentioned in the report, checks the DAG configuration and skipped tasks, verifies the raw partition is absent and compares the single matching landing object with the sensor path and deadline. Missing evidence, conflicting timestamps, duplicate objects and ambiguous matches require investigation.

The two supported conditions are defined in code. The remedy, author and source come from a reviewed decision. On a new decision the desk adds the observed condition to the approved memory and records any earlier late-file IDs excluded by a folder exception. The local `proposal_checks` row preserves evidence, exclusions, separate conversation and search timings, and any approval block. A retrieved hit must match both the original local review and the new observation. Older inventory fixes without a reviewed condition cannot use the shortcut.

A match goes to the shift resolver as one adaptation request with current evidence and one approved source. A weak or missing citation, low confidence or an apparent timeout extension for a folder mismatch sends the ticket to the specialist. The desk suppresses previous conversations and extracted observations for this path so that excluded remedies cannot return through the brief. The action check uses text patterns and can miss paraphrases. Review remains required. The [dashboard](phase-2-demo.md) separates historical replay from the current simulator and live decisions.

### General flow

```mermaid
sequenceDiagram
    participant O as orchestrator
    participant M as Meko
    participant T as triage
    participant R as resolver (eu/us)
    participant S as specialist
    participant DB as store
    participant H as reviewer
    O->>M: conversation_create(ticket)
    O->>M: context_search(ticket text, limit 25)
    O->>T: ticket + search results (saved fixes in short form)
    T-->>O: family, signature, which fixes apply, route
    alt a saved fix in triage's family or marked as applying
        O->>R: ticket + those fixes in full (8-step budget)
        R-->>O: proposal reusing a fix, or notes that none applies
        opt no fix applies and confidence below high
            O->>S: ticket + context + resolver's notes
            S-->>O: proposal
        end
    else no matching fix
        O->>S: ticket + context (route: investigate), or the resolver otherwise
        S-->>O: proposal
    end
    O->>DB: proposal (pending)
    H->>DB: approve / reject with the right fix / escalated with the other team's fix
    opt new approved fix, or the person's fix
        O->>M: memory_add(fix text, metadata.fix_id, agent_id = who learned it)
    end
    O->>M: artifact_put(RCA report)
    O->>M: conversation_add_message(input = ticket, output = proposal + decision)
    O->>M: track_token_usage(the ticket's LLM tokens)
```

The `kb` arm runs the same flow with `knowledgebase_search` in place of `context_search` and makes no writes; the `none` arm calls no Meko at all.

Turns are logged **after** the decision. The ticket goes in the turn's `input` and the reviewed outcome in its `output`. Rejected actions remain in the RCA as an explicitly labeled proposal. The conversation records the correction. A live correction uses the reviewer's fields. A blank lesson repeats their fix verbatim. The evaluation runner alone loads the reference solutions and marks simulated reviews in metadata.

## 4. How each Meko feature is used

| Meko feature | Use | Notes |
|---|---|---|
| Datapack | One per evaluation (§6); `pipeline-support` is the dev sandbox | Free plan: 10 datapack creations in total, deleted ones included. The December 24 run had to reuse one (§6) |
| Project | "Never Solve It Twice" files the evaluation datapacks (folder `evaluations`) and the sandbox (folder `sandbox`) | `project_stats` totals searches, conversations, artifacts and knowledge files across them |
| Knowledge base | 9 docs: pipeline overview, 6 runbooks, SLA and escalation policy, re-run guide | Uploaded through a presigned S3 URL and indexed, once per datapack |
| `context_search` | First call on every ticket: memory, knowledge base and past conversations at once, `limit=25`, `conversation_hit_distance=0.5` | `match_quality` and the top memory score are logged per ticket |
| Memory (`memory_add`) | One memory per reviewed new fix, with `fix_id`, `family`, `ticket_id`, `proposal_id`, `run_id`, `approved_by`, `reviewer_type` and `source` in metadata | `source` distinguishes agent proposals, live corrections and simulated corrections |
| Memory Meko extracts itself | Observations Meko draws from logged tickets | Passed to agents as background (at most 3), never as fixes |
| Learnings → collective memory (`memory_promote`) | After a measured run, fixes that were reused and approved again are promoted ([eval/promote.py](../eval/promote.py)) | A promoted fix leaves the agents' recall in that datapack (§8), so never during a run |
| Conversations | One per ticket, one turn per decision, with `plan` and `reasoning` | Also a recall channel: similar earlier tickets come back in `context_search` |
| Artifacts (`artifact_put`) | An RCA report (`rca-<ticket>.md`) for every decided ticket | |
| Decision traces (REST) | `GET .../messages/{id}/decision-trace` on the approval page: the memory and KB hits behind a turn, with the applied fix marked | Proves which fix an agent reused |
| `track_token_usage` | The ticket's LLM tokens, recorded against its logged turn | Meko's own `token_savings` figures are flat estimates, so ours come from the LLM usage payloads |
| Self-learning (`selflearning_*`) | Dashboard loads status, recent weak queries and shortfalls for a selected datapack. | Explicit verification is limited to live demo datapacks. See [the demo walkthrough](phase-2-demo.md). |
| Postgres (AMP) | Not available to us: its REST endpoints return 404 (§8). Access requested from Meko | The store keeps to portable SQL |

### Meko behaviour this design relies on (verified 2026-12-16)

- **Memory is shared across `agent_id`s** within one user and datapack. A search with any `agent_id` sees every agent's memories, so cross-agent reuse works with no extra setup, and the approval gate has to sit before `memory_add`.
- **Conversation history is shared too.** A search leaves out the turns of the conversation it's called from, so each ticket uses its own conversation.
- **Logged turns create memories only from their `input`.** Memory of fixes stays under our control.
- **The memory bucket has no relevance floor.** An unrelated ticket still got the one stored fix back (score 0.38, against 0.53 for a matching one). So agents must judge applicability, and the ticket set includes near-miss tickets to measure wrong reuse (§6).
- **The conversation similarity cut-off is strict by default.** A paraphrased repeat matched only after it was loosened (distance 0.41), hence `conversation_hit_distance=0.5`.

## 5. Data model

SQLite in `eval/results/store.db`. Existing stores gain two tables on opening. Historical proposals retain their original IDs and have no reconstructed audit rows.

| Table | Key columns |
|---|---|
| `runs` | `run_id`, `arm`, `datapack_id`, `model`, `ticket_ids`, `started_at`, `finished_at` |
| `proposals` | `proposal_id`, `run_id`, `ticket_id`, `agent_id`, `triage`, `proposal`, `conversation_id`, `route`, `reused_fix_id`, `confidence`, `status` (pending, approved, rejected, escalated) |
| `decisions` | `proposal_id`, `decided_by`, `decision`, `fix_text` (the person's fix), `note`, `decided_at` |
| `proposal_context` | `proposal_id`, `datapack_id`, `returned_ids`, `shown_ids`, `cited_fix_id`, `source_run_id`, `source_memory_id` |
| `writebacks` | `proposal_id`, `stage`, `fix_id`, frozen delivery `payload`, Meko `message_id` |
| `fixes` | `run_id`, `fix_id`, `fix_key`, `family`, `source_ticket_id`, `learned_by`, `memory_id`, `text`, `times_reused`, `promoted` |
| `ticket_results` | one row per ticket per run (§6 metrics) |

### Recovering a decision

Each live attempt has a unique run ID. Changing the ticket or datapack clears the active form. SQLite serializes reviewers with `BEGIN IMMEDIATE` and commits the decision, reuse increment, outbound payload and any evaluation metrics together. The network calls happen after commit. A second submission can resume the original outcome. It cannot replace it.

For an interrupted live review, select the original datapack and use **Resume saved decision**. For a benchmark, use `python eval/run.py --resume-run <run-id>` with the same code, model, dataset and budget. This resumes one arm and counts prior tickets toward the budget. A recorded ticket skips diagnosis and grading. The [Meko MCP reference](https://docs.mekodata.ai/reference/mcp-server/) describes the message seed. Replays use the proposal ID as that seed and resend identical artifact bytes.

After a lost memory acknowledgement, recovery searches the originating conversation for the exact proposal and content. It stops if the result is ambiguous or still missing. Token tracking has no automatic retry after a lost acknowledgement. **Stop concurrent retries and check the Meko conversation, memory and trace first.** A missing search hit alone cannot prove a write failed.

Only after confirming the remote state, run `python writeback.py --proposal <proposal-id> --confirmed <state>`. Use `usage-recorded` to acknowledge recorded telemetry, or `usage-absent` or `memory-absent` to permit another attempt for a confirmed missing operation. The command changes only the matching local checkpoint. Resume the original operation as above. If unsure, leave the checkpoint unchanged.

## 6. Evaluation

**Arms.** All arms run the same model, prompts, effort, tools and ticket order:

| Arm | Context | Purpose |
|---|---|---|
| `none` | No Meko | Floor: the LLM with pipeline tools only |
| `kb` | `knowledgebase_search` only, no writes | **Baseline**: a classic RAG support bot with memory off |
| `full` | `context_search` plus write-back | The system |

The headline compares `kb` with `full`. It measures the combined effect of shared memory, conversation retrieval and routing. The `none` arm provides a baseline without runbooks.

**Clean state.** Each evaluation creates a fresh datapack (`datapack_create`) named `nsit-eval-<YYYYMMDD>-<4 hex>` (names are unique across the whole platform, hence the random suffix), uploads `data/knowledge/` and waits until every file is indexed. The arms run in the order `none`, `kb`, `full`; `kb` only reads, so `full` starts from an empty memory. The datapack is kept afterwards as evidence and for the demo. Forking isn't scriptable (the fork endpoints refuse API keys), and memory and conversation history can't be reliably cleared in place.

One exception: on December 24, `datapack_create` failed with an internal error. So the `kb` and `full` arms ran in the existing `nsit-eval-20261221-ab92`, whose 9 indexed documents matched ours by checksum. The `full` arm used a filtering client, [eval/scoped.py](../eval/scoped.py), which passes the agents only that run's reviewed fixes and withholds past conversations and automatic observations. Older memories can still occupy search positions. [docs/phase-3.md](phase-3.md) has the details.

**Ticket set** ([data/](../data/README.md)): 45 tickets from 2026-11-02 to 2026-12-15, in 10 families, in a fixed order that interleaves the families. A fictional company, Bramblecote Foods, provides one consistent world, and tickets refer back to earlier incidents the way real ones do.
- 6 families have a runbook, so their first occurrence can be worked from the KB. The other 4 (`rate_limit`, `timezone_cutoff`, `extract_timeout`, `stale_report`) don't: the first occurrence has to be diagnosed with the tools or escalated to a person, whose fix then serves the repeats (objective 3).
- Each fix depends on environment-specific details the generic runbook lacks: the schema file a DAG passes to BigQuery, a pinned secret version, an Airflow Variable, an unused read-only replica. That's what memory adds beyond the KB. The validator checks that the KB doesn't give away the 4 no-runbook fixes.
- 7 **near-miss** tickets, one in each of 7 families, share their family's symptom but have a different root cause: a renamed column instead of a new one, `'N/A'` instead of a German number format, an expired SQL login instead of a GCP key, a VPN outage that also shows `HYT00`. Reusing the stored fix there is an error, and is counted as one.
- Each family's first ticket is followed by a repeat on the other resolver shift.
- `python eval/validate_data.py` checks all of this, plus every placeholder and every reference into the world.

**Simulated reviewer.** A judge (`claude-haiku-5-5` with a rubric) compares each proposal with the ticket's reference fix: root cause, required actions, actions that must not be taken, and who to escalate to. It accepts equivalent approaches. A correct proposal is approved. Otherwise a person's fix (the dataset's `human_note`) is recorded, as an escalation if the agent escalated, else as a rejection. This keeps runs unattended with the approval gate's semantics; the demo uses the real page.

**Per-ticket metrics** (`ticket_results`):

| Field | Definition |
|---|---|
| `occurrence`, `first_time`, `near_miss` | Position of the ticket within its family; first occurrence, repeat or near-miss |
| `wall_ms`, `llm_ms`, `meko_ms` | From ticket start to proposal ready, and the LLM and Meko time inside it. Excludes client connect, the decision, the judge and the write-back |
| `input_tokens`, `cache_read_tokens`, `cache_write_tokens`, `output_tokens` | Summed over the agents' Messages API calls (thinking is billed as output). Judge tokens are excluded |
| `llm_calls`, `tool_steps`, `meko_calls` | Messages API requests, simulated pipeline tool calls, Meko calls |
| `cost_usd`, `judge_cost_usd` | Priced from the usage payloads |
| `route` | `resolver`, `specialist`, or `resolver>specialist` (the known-fix check handed over) |
| `reused_fix_id`, `reused_from_agent`, `cross_agent` | Verified proposal citation and its author. Count a reuse only when `decision = 'approved'`. New runs set the cross-agent flag for approved transfers only. The report separates simulated corrections from agent transfers. |
| `match_quality`, `top_memory_score` | From the ticket's search |
| `fix_correct`, `wrong_reuse`, `escalated`, `decision` | A citation that fails source verification or cites a different root cause sets `wrong_reuse` and blocks approval regardless of the judge's verdict. |

**Output:** `python eval/report.py` writes `eval/results/report-<full run id>/`: `results.csv`, `summary.md` (headline table for repeats, the table by ticket kind and arm, every reuse) and three charts (effort first-time against repeat; correct fixes by kind; tool steps per ticket in order).

**Meko budget.** Free allowances are one-time totals. Meko doubled them in December, to 1,000 searches of each kind, 1,000 conversation turns and 10,000 memory adds. One evaluation uses about 45 KB searches, 45 context searches, 45 turns and 15-25 memory adds. Development used a 10-ticket subset.

## 7. LLM layer

- **Model:** `claude-haiku-5-5` for all agents and the judge. The project's API budget was a $5 credit: on Opus 5.5 one full evaluation would cost about $30, on Haiku 5.5 ($0.10 / $0.50 per million tokens) under $1. Every arm uses the same model, so the comparison stays fair. Switching is the `MODEL` line in `agents.py`, plus the `PRICE` table.
- **Effort,** set explicitly: triage and resolver `medium`, specialist and judge `high`. Thinking stays on (adaptive, the default): with JSON output and tools together, Haiku 5.5 can skip a needed tool call when thinking is off. Effort is held constant across arms.
- **API:** Messages API, with the tool loop written by us. Not Managed Agents: the eval needs per-request usage, step counts and wall time without session or container overhead. Meko calls must be deterministic orchestrator code, and writes must wait for the decision.
- **Structured outputs:** `output_config.format` with a JSON schema for triage, proposals and the judge; the resolver gets its tools and the output format in the same request, and its last turn is the proposal. Tools use `strict: true` with `tool_choice: auto`.
- **Refusals:** Haiku 5.5 has no server-side fallback, so a refusal stops the ticket with an error.
- **Prompt caching:** system prompts and tool definitions are stable and cached. Cache reads are counted separately in the metrics.
- **Cost control:** `agents.Usage.cost_usd` prices every request; `ticket_results` stores `cost_usd` (agents) and `judge_cost_usd`; `eval/run.py --budget-usd` stops before the next ticket once the cap is reached. A full three-arm evaluation of 45 tickets cost $0.87 on December 21 and $0.73 on December 24.

## 8. Open items and findings

| Item | Status |
|---|---|
| **Postgres (AMP)** | The AMP REST endpoints return 404 for our datapacks, and the portal shows no database option on any plan. Access requested from Meko. Until then the store runs on SQLite with portable SQL |
| Self-learning | In the dashboard ([app/learning.py](../app/learning.py)): status, weak queries, shortfalls and an explicit replay for a selected datapack. Not part of the measured runs |
| One run per configuration | Three versions scored 27/28, 23/28 and 22/28 correct repeats. The code changed between runs, so repeat each configuration before estimating variability |

### Findings from the spikes and runs (newest first)

| Question | Finding | Design consequence |
|---|---|---|
| December 24 run (45 tickets, `nsit-eval-20261221-ab92`, filtering client) | Repeats, full against kb: correct 22/28 against 13/28, tokens 39.1k against 50.0k (−22%), time 28.1 s against 36.8 s (−24%), steps 10.2 against 13.3. Look-alikes 6/7 with no wrong reuse. 17 approved reuses, 9 of them across agents. The inventory path fell back to the specialist on T-013, T-024 and T-044, and withheld all three late-file fixes on T-033 | The README headline. Method, caveats and the decision browser: [docs/phase-3.md](phase-3.md) |
| Final evaluation (45 tickets, `nsit-eval-20261221-69cb`) | Repeats, full against kb: correct 27/28 against 13/28, steps 8.2 against 12.8, cost per correct fix 6.7 against 9.6 m$; but tokens 63.6k against 45.2k (+41%) and cost per ticket +45%. First-time tickets in full: 107k tokens against 48k. With `limit=25`, about 10 of the 23 curated fixes reach every request (20k characters for T-040, 2 of them in its family, ranked 1st and 2nd), so a request averages 13.4k tokens against 7.2k in kb. The known-fix lane opens on any curated fix, so 7 of 10 first-time tickets spent 8 resolver steps before the specialist. Near-miss: 4/7 against 5/7, one wrong reuse | Triage sees every returned fix in short form (signature and lesson). The other agents get in full only the fixes in triage's family or marked as applying (at most 3) plus the best-scoring one, and the known-fix lane opens only for those. **Rerun of the Meko arm** (`nsit-eval-20261221-7bfa`): repeat tokens 43.7k against 45.2k in kb (-3%), first-time 69k, cost per correct fix 6.1 against 9.6 m$, correct 23/28 (3 of the 5 misses applied the right fix but left out a step), near-miss 5/7 with no wrong reuse |
| `memory_add` on a similar fix | Text is stored verbatim. Every call is an `ADD`, even an exact duplicate. `metadata` (with `fix_id`) comes back in `memory_search` and `context_search` hits | The curator deduplicates: a memory only for a new approved fix. A reuse is counted in `fixes.times_reused`, not written again. Memory text format: `Fix <fix_id> (<family>): <signature>. Root cause: ... Fix: ...` |
| `memory_promote` | The memory leaves mem0 and becomes a KB chunk with its text and `metadata_filters = {source: memory, agent_id, memory_id}`, but not our metadata. Its vector distance to a near-identical query was 0.99 (a keyword-only hit), so the KB cut-off in `context_search` drops it | No promotion during measured runs: a promoted fix would vanish from recall. After a run, fixes that were reused and approved again are promoted, giving the collective-memory view in the portal. `fix_id` stays recoverable from the text and from `memory_id` |
| Decision trace | `GET .../messages/{id}/decision-trace` shows the memory hits (text and score) and KB hits (document name and chunk) of searches made in the same conversation before the turn, plus our `plan` and `reasoning`, Meko's model, tokens and latency. No memory ids | The demo shows which fix was reused from the trace; `fix_id` has to be in the memory text |
| Extraction from logged turns | Meko extracted one memory from a turn's `input` only ("User encountered a load failure... field 'bundle_id'"), with no metadata. Nothing came from `output` | Ticket in `input`, proposal in `output`: a fix becomes a memory only through an approved `memory_add`. Triage treats memory hits without `fix_id` as context, not as reusable fixes |
| Conversation cut-off | A paraphrased repeat sat at distance 0.43 and missed at the default cut-off; an unrelated turn sat at 0.59 | Pass `conversation_hit_distance=0.5`; re-tune on the dev subset |
| Live test on the approval page | The reused fix came 10th of 10 memory hits (0.41), below nine observations Meko extracted from earlier tickets (0.43-0.64) | `context_search` uses `limit=25`, so curated fixes stay in reach as tickets accumulate; the agents still see every fix and at most 3 observations |
| Result (dev run 5) | Repeats with memory against KB only: correct 5/5 against 3/5, steps 8.0 against 14.6, LLM calls 4.6 against 6.6, tokens 39.8k against 47.7k, wall time level (29.5 s against 27.9 s; Meko adds 2.5 s). Cost per repeat 15% higher (cache writes of the larger first context, slightly more output), but cost per correct repeat about 30% lower (4.9 against 7.1 milli-dollars) | Design frozen for the final evaluation |
| Context and output size (dev run 4) | Repeats in full: 4/5 correct (kb 1/5), 10.6 steps (kb 15.4), but more tokens (62k against 56k) and time (52 s against 31 s). Each full request carried 10.1k input and 1.5k output tokens, against 6.6k and 0.8k in kb | The known-fix lane gets only the curated fixes and triage's read; the specialist keeps the full context. Proposals are kept tight in every arm. LLM and Meko time are recorded separately |
| Fix labels and routing (dev run 3) | 4 of 5 repeats reused a fix learned by another agent; T-013 took 6 steps and 23k tokens against 20 steps and 52k in kb. But fixes were filed under triage's first-guess family (a stale report filed as `duplicate_load`), so family routing missed, and vague tickets still misled triage | A fix is filed under the family the diagnosis showed. **Known-fix lane:** whenever the search returns a curated fix, the resolver checks the known fixes first on an 8-step budget; if none applies, it hands its notes to the specialist. `reused_fix_id` is set only for a fix actually applied |
| Triage on vague and look-alike tickets (dev run 2) | With the curated fixes visible, triage still marked them "doesn't apply": a vague ticket ("customer data not updating?") shows no mechanism, and it read a fix learned on `erp_raw.orders` as specific to that table | Every saved fix carries a general **lesson** next to the instance details. Routing is by family: a ticket with a same-family known fix goes to the resolver, which checks those fixes first with the tools |
| Extraction at scale (dev run 1) | Meko extracts a memory from every logged ticket. Those extracted memories scored 0.46-0.81 against a repeat ticket, above the curated fix, and filled 4 of the top 5 memory hits, so the matching fix never reached triage | `context_search` asks for 10 memories; the context keeps every curated fix and at most 3 extracted ones, labeled as past observations, not fixes |

## 9. Repository layout

```
meko_client.py        # MCP client for Meko
store.py              # SQLite store (portable SQL)
pipeline_sim.py       # the 15 simulated pipeline tools over data/fixtures/
agents.py             # triage, resolver, specialist and judge on the Messages API; token accounting
orchestrator.py       # one ticket end to end per arm, source checks, the decision, gated write-back
inventory.py          # read-only evidence checks and reuse conditions for missing inventory snapshots
writeback.py          # delivery checkpoints to Meko and recovery after an uncertain write
eval/run.py           # creates the eval datapack, uploads the KB, runs the arms (retries network errors)
eval/scoped.py        # the December 24 full arm in an existing datapack, with only that run's fixes
eval/report.py        # results.csv, summary.md and three charts for a none/kb/full trio
eval/scorecard.py     # measurements.md, scorecard.json and decision records for one comparison store
eval/audit.py         # offline check of approved reuses against the exported Meko traces
eval/traces.py        # exports the trace projection from Meko's REST API
eval/probe.py         # two live searches for the unseen inventory reports
eval/package.py       # builds a portable ZIP from an allowlist (not committed)
eval/promote.py       # after a run: promote fixes reused and re-approved into collective memory
eval/validate_data.py # checks the dataset, the holdouts and the live demo tickets
tests/                # offline tests (stub agents, fake Meko, Streamlit test harness)
app/approve.py        # Streamlit approval page: run the agents live, approve or correct, see Meko's trace
app/dashboard.py      # offline replay and benchmark, live desk, self-learning (app/replay.py, app/learning.py)
data/knowledge/       # 9 docs uploaded to the KB: overview, runbooks, policy, re-run guide
data/tickets/         # tickets.jsonl (45 tickets), holdouts.jsonl (2) and fixes.json (17 root causes)
data/fixtures/        # world.json (pipeline state) and incidents.json (per-fix overrides)
data/demo/            # live-tickets.jsonl: 2 unseen tickets for a live demo, outside every benchmark
```
