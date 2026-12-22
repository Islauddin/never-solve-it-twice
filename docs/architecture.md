# Architecture — Never Solve It Twice

A multi-agent support desk for data-pipeline incidents in a fictional ERP (SQL Server) → GCS → BigQuery pipeline. Agents search Meko before they work a ticket. A fix enters shared memory only after a human approves it. Every repeat incident is measured against its first occurrence.

Status: Phase 1 design, 2026-12-16. Items marked **(spike)** are checked against the live server in Phase 3, before the code relies on them.

## 1. Design principles

1. **Search before solving.** The first thing every ticket does is one Meko search. The orchestrator code makes the call, not the model, so it can't be skipped.
2. **Nothing unapproved reaches shared memory.** Proposed fixes wait in Postgres until a human decides. Only approved fixes are written with `memory_add`.
3. **Every reuse is attributable.** Each fix has a `fix_id`, carried in memory metadata, in the conversation turn and in the results table, so a reused fix traces back to the agent that learned it.
4. **The comparison is fair.** All arms run the same model, prompts, effort levels, tools and ticket order. Only the context source changes.

## 2. Components

```
data/tickets/tickets.jsonl ──► orchestrator ──► triage ──► resolver_eu | resolver_us ──► proposal
                                   │               │              │ (simulated pipeline tools)
                                   │               ▼              ▼
                                   │          Meko search     specialist (novel / low confidence)
                                   ▼                                │
                              Postgres store ◄── proposal ──────────┘
                                   │
                                   ▼
                         human approval (Streamlit) ──approve──► curator ──► Meko: memory_add,
                                   │                                         conversation turn,
                                   └──reject──► curator ──► Meko: conversation turn (labeled rejected)
```

| Component | Kind | Role |
|---|---|---|
| `orchestrator` | code | Runs one ticket end to end; makes every Meko call; times and counts everything |
| `triage` | LLM, `agent_id=triage` | Classifies the ticket (family, error signature, severity), reads the Meko results and judges which past fixes actually apply |
| `resolver_eu`, `resolver_us` | LLM + tools | Two shifts of the same resolver. Diagnoses with simulated pipeline tools and proposes a fix, citing any reused `fix_id`. Tickets go to a shift by their timestamp, so repeats often land on the *other* resolver: that is the cross-agent reuse the challenge asks for |
| `specialist` | LLM + tools | Novel or low-confidence tickets: more tools, higher effort. Escalates to a human when still unsure, or when the escalation policy requires it |
| human approval | Streamlit app (`app/`) | Approve, edit or reject a proposal; write the fix for an escalated ticket. In eval runs a scripted reviewer stands in (§6) |
| `curator` | code | Turns a decision into Meko writes: memory, conversation turn, RCA artifact, token usage |
| store | SQL | Tickets, proposals, decisions, per-ticket metrics. Postgres in Meko (AMP) when available; SQLite locally until then (§5) |
| simulated pipeline | code | 15 read-only tools (`get_dag_run`, `get_task_log`, `get_dag_config`, `get_job_error`, `get_table_schema`, `read_gcs_object`, `get_source_columns`, `sample_values`, `get_partition_stats`, `list_gcs_objects`, `get_quota_usage`, `get_dq_results`, `get_credential_status`, `get_connection_status`, `get_erp_job_history`). They answer from `data/fixtures/world.json`, with the ticket's incident overrides from `incidents.json`; the contract is in [data/README.md](../data/README.md). Each call counts as a tool step. A first-time diagnosis has to explore; a reused fix only needs to confirm the signature |

## 3. Ticket flow

```mermaid
sequenceDiagram
    participant O as orchestrator
    participant M as Meko
    participant T as triage
    participant R as resolver (eu/us)
    participant S as specialist
    participant DB as store
    participant H as human
    O->>M: conversation_create(ticket)
    O->>M: context_search(ticket text)  [kb arm: knowledgebase_search]
    O->>T: ticket + search results
    T-->>O: family, signature, applicable fix_ids, route
    alt known fix or runbook
        O->>R: ticket + triage packet
        R->>R: verify with pipeline tools
        R-->>O: proposal (root cause, steps, reused fix_id, confidence)
    else novel or low confidence
        O->>S: ticket + triage packet
        S-->>O: proposal, or "escalate"
    end
    O->>DB: proposal (pending)
    H->>DB: approve / edit / reject / write fix
    O->>M: conversation_add_message(input = ticket, output = proposal + decision)
    opt approved
        O->>M: memory_add(fix text, metadata.fix_id, agent_id = proposing agent)
        O->>M: artifact_put(RCA report)
    end
    O->>M: track_token_usage(per LLM call)
```

Turns are logged **after** the decision, so conversation history only ever holds decided outcomes. Rejected fixes are logged too, labeled rejected, so agents can learn which approaches failed. The ticket goes in the turn's `input` and the agent's proposal in its `output`. Meko extracts memories from the user side of a turn, so a fix can never become a memory by that route, only through an approved `memory_add`.

## 4. How each Meko feature is used

| Meko feature | Use | Notes |
|---|---|---|
| Datapack | One per evaluation (§6); `pipeline-support` stays the dev sandbox | Free plan: 5 datapacks |
| Knowledge base | Runbooks, pipeline docs, SLA and escalation policy | Uploaded once per datapack |
| `context_search` | First call on every ticket (memory, KB and past conversations at once) | `match_quality` logged per ticket: it should rise from first occurrence to repeats |
| Memory (`memory_add`) | One memory per approved fix, with `metadata = {fix_id, family, ticket_id, approved_by, run_id}` | `agent_id` = the agent that proposed the fix, so a hit shows who learned it |
| Learnings → collective memory (`memory_promote`) | A fix approved once is a learning. After it is reused and approved again, it is promoted to collective memory | **(spike)** how a promoted fix comes back from `context_search` (KB bucket, and whether `fix_id` survives) |
| Conversations | One per ticket, one turn per decision, with `plan` and `reasoning` | Also a recall channel across tickets |
| Artifacts | Versioned RCA report per resolved ticket (`artifact_put`) | Content hash stored with the ticket |
| Decision traces | REST `GET .../messages/{id}/decision-trace` shows the searches and memories behind a turn | **(spike)** exact content; used in the demo and the report |
| `track_token_usage` | Every agent LLM call, under the ticket's conversation | Meko's own `token_savings` figures are flat estimates, so ours come from the LLM usage payloads |
| Self-learning | `selflearning_status` / `query_log` after a run: weak searches on first occurrences, strong on repeats | Shown in the report |
| Postgres (AMP) | Store tables (§5) | Not yet available to us (§8) |

### Meko behaviour this design relies on (verified 2026-12-16)

- **Memory is shared across `agent_id`s** within one user and datapack. A search with any `agent_id` sees every agent's memories, so cross-agent reuse works with no extra setup.
- **Conversation history is shared too.** `resolver_b` found a turn written by `claude_code:meko`. A search leaves out the turns of the conversation it's called from, so each ticket uses its own conversation.
- **Logged turns didn't create memories** (none appeared minutes later). Memory stays under our control.
- **The memory bucket has no relevance floor.** An unrelated ticket still got the one stored fix back (score 0.38, against 0.53 for a matching one). So triage must judge applicability, and the ticket set includes near-miss tickets to measure wrong reuse (§6).
- **The conversation similarity cut-off is strict by default.** A paraphrased repeat matched only after it was loosened (hit at distance 0.41). We pass `conversation_hit_distance` explicitly and tune it on the ticket set. **(spike)**

## 5. Data model

The SQL is kept to the subset that runs on both Postgres and SQLite, so switching to AMP only changes the connection string.

| Table | Key columns |
|---|---|
| `tickets` | `ticket_id`, `family`, `occurrence`, `near_miss`, `created_at`, `text`, `expected_fix`, `human_fix` |
| `runs` | `run_id`, `arm`, `datapack_id`, `model`, `started_at`, `git_sha` |
| `proposals` | `proposal_id`, `run_id`, `ticket_id`, `agent_id`, `root_cause`, `steps`, `reused_fix_id`, `confidence`, `status` (pending/approved/rejected/escalated) |
| `decisions` | `proposal_id`, `decided_by`, `decision`, `edited_fix`, `note`, `decided_at` |
| `fixes` | `fix_id`, `family`, `source_ticket_id`, `learned_by_agent`, `memory_id`, `promoted`, `times_reused` |
| `ticket_results` | one row per ticket per run (§6 metrics) |

## 6. Evaluation

**Arms.** All arms run the same model, prompts, effort, tools and ticket order:

| Arm | Context | Purpose |
|---|---|---|
| `none` | No Meko | Floor: the LLM with pipeline tools only |
| `kb` | `knowledgebase_search` only, no writes | **Baseline**: a classic RAG support bot with memory off |
| `full` | `context_search` plus write-back | The system |

The headline is `kb` against `full`, which isolates what shared memory adds on top of runbooks. `none` shows what the runbooks alone are worth.

**Clean state.** Each evaluation creates a fresh datapack (`datapack_create`) named `nsit-eval-<YYYYMMDD>-<4 hex>`; names must be unique across the whole platform, hence the random suffix. It then uploads `data/knowledge/` into it and waits until every file is indexed. The Free plan holds 5 datapacks and two are taken (default, `pipeline-support`), so at most three evaluations can be kept at once. An old one is deleted only with the owner's confirmation. The `kb` arm only reads, so it runs first; then the `full` arm runs in the same datapack. The datapack is kept afterwards as evidence and as the demo's portal view. Forking isn't scriptable (the fork endpoints refuse API keys), and memory and conversation history can't be reliably cleared in place.

**Ticket set** ([data/](../data/README.md), built in Phase 2): 45 tickets from 2026-11-02 to 2026-12-15, in 10 families, in a fixed order that interleaves the families. A fictional company, Bramblecote Foods, provides one consistent world, and tickets refer back to earlier incidents the way real ones do.
- 6 families have a runbook, so their first occurrence can be worked from the KB. The other 4 (`rate_limit`, `timezone_cutoff`, `extract_timeout`, `stale_report`) don't: the first occurrence has to be diagnosed with the tools or escalated to a human, whose fix then serves the repeats (objective 3).
- Each fix depends on environment-specific details the generic runbook lacks: the schema file a DAG passes to BigQuery, a pinned secret version, an Airflow Variable, an unused read-only replica. That's what memory adds beyond the KB. The validator checks that the KB doesn't give away the 4 no-runbook fixes.
- 7 **near-miss** tickets, one in each of 7 families, share their family's symptom but have a different root cause: a renamed column instead of a new one, `'N/A'` instead of a German number format, an expired SQL login instead of a GCP key, a VPN outage that also shows `HYT00`. Reusing the stored fix there is an error, and is counted as one.
- Each family's first ticket is followed by a repeat on the other resolver shift.
- `python eval/validate_data.py` checks all of this, plus every placeholder and every reference into the world.

**Simulated human in eval runs.** A judge (an LLM call with a rubric) compares each proposal with the ticket's `expected_fix`. It approves if they match and rejects if not. For escalations it supplies the ticket's `human_fix`. This keeps runs unattended while keeping the approval gate's semantics. The demo uses the real Streamlit page.

**Per-ticket metrics** (`ticket_results`):

| Field | Definition |
|---|---|
| `occurrence`, `first_time` | Position of the ticket within its family; first occurrence or repeat |
| `wall_ms` | From ticket start to proposal ready. Includes LLM, Meko and tool time; excludes client connect, human wait and the judge |
| `input_tokens`, `cache_read_tokens`, `cache_write_tokens`, `output_tokens` | Summed over the agents' Messages API calls (thinking is billed as output). Judge tokens are excluded |
| `llm_calls`, `tool_steps`, `meko_calls` | Messages API requests, simulated pipeline tool calls, Meko calls |
| `route` | reuse / runbook / specialist / human |
| `reused_fix_id`, `reused_from_agent`, `cross_agent` | Which fix was applied, who learned it, and whether that was a different agent |
| `match_quality`, `top_memory_score` | From the ticket's search |
| `fix_correct`, `wrong_reuse` | From the judge; `wrong_reuse` = a reused fix on a near-miss ticket |

**Output:** `eval/results/<run_id>/` with `results.csv`, `summary.md` and charts:
- steps, tokens and time by occurrence × arm;
- `match_quality` over ticket order;
- a cross-agent reuse table;
- wrong-reuse rate.

**Meko budget.** Free allowances are one-time totals: 500 context searches, 500 KB searches, 500 conversation turns, 5,000 memory adds. One evaluation costs about 45 KB searches, 45 context searches, ~45–90 turns and ~25 memory adds. Development runs use a 10-ticket subset. We'll request extra credits on the Meko Discord before Phase 4.

## 7. LLM layer

- **Model:** `claude-haiku-5-5` for all agents and the judge (2026-12-18). The project's API budget is a $5 credit. On Opus 5.5 one full evaluation would cost about $30; on Haiku 5.5 ($0.10 / $0.50 per million tokens) it costs about $1.10. Every arm uses the same model, so the comparison stays fair. Switching back is the one `MODEL` line in `agents.py`, plus the `PRICE` table.
- **Effort,** set explicitly: triage `medium`, resolver, specialist and judge `high`. Thinking stays on (adaptive, the default): with JSON output and tools together, Haiku 5.5 can skip a needed tool call when thinking is off. Effort is held constant across arms.
- **API:** Messages API, with the tool loop written by us. Not Managed Agents: the eval needs per-request usage, step counts and wall time without session or container overhead. Meko calls must be deterministic orchestrator code, and writes must wait for approval.
- **Structured outputs:** `output_config.format` with a JSON schema for triage, proposals and the judge; the resolver gets its tools and the output format in the same request, and its last turn is the proposal. Tools use `strict: true` with `tool_choice: auto`.
- **Refusals:** Haiku 5.5 has no server-side fallback, so a refusal stops the ticket with an error.
- **Prompt caching:** system prompts and tool definitions are stable, and Haiku 5.5 caches prefixes from 512 tokens, so they're cached. Cache reads are counted separately in the metrics.
- **Cost control:** `agents.Usage.cost_usd` prices every request; `ticket_results` stores `cost_usd` (agents) and `judge_cost_usd`; `eval/run.py --budget-usd` stops before the next ticket once the cap is reached. Measured: one first-time ticket in the `none` arm took 7 requests, 47k tokens, 60 s and $0.008.

## 8. Open items and risks

| Item | Status / plan |
|---|---|
| **Postgres (AMP)** | The AMP REST endpoints return 404 for our datapack, though the Free plan lists a 0.5 vCPU Postgres endpoint. Next: check the portal for a Postgres/database option, or ask on the Meko Discord. Until then the store runs on SQLite with portable SQL. `psycopg` is not installed yet |
| Meko allowances | One-time totals on Free. Request extra credits; develop on a subset |

### Spike results (2026-12-18, `pipeline-support`)

| Question | Finding | Design consequence |
|---|---|---|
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
meko_client.py        # MCP client (verified live)
store.py              # SQL store: SQLite now, AMP Postgres later
pipeline_sim.py       # the 15 simulated pipeline tools over data/fixtures/
agents.py             # triage, resolver, specialist and judge on the Messages API; token accounting
orchestrator.py       # one ticket end to end per arm, review, gated write-back to Meko
eval/run.py           # creates the eval datapack, uploads the KB, runs the arms (retries network errors)
eval/report.py        # results.csv, summary.md and three charts for a none/kb/full trio
eval/promote.py       # after a run: promote fixes reused and re-approved into collective memory
tests/                # offline tests (stub agents, fake Meko)
app/approve.py        # Streamlit approval page: run the agents live, approve or correct, see Meko's trace
data/knowledge/       # 9 docs uploaded to the KB: overview, runbooks, policy, re-run guide
data/tickets/         # tickets.jsonl (45 tickets) and fixes.json (17 root causes)
data/fixtures/        # world.json (pipeline state) and incidents.json (per-fix overrides)
eval/validate_data.py # checks the dataset
```
