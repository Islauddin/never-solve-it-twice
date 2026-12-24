# Never Solve It Twice

A multi-agent support desk for data-pipeline incidents that learns from every approved fix. Agents search [Meko](https://mekodata.ai) before they work a ticket, reuse fixes other agents (or people) learned, and only fixes a reviewer approves become shared memory.

Built for ContextCon by YugabyteDB, [Challenge 02: Agentic support](https://www.hackerearth.com/lp/challenges/contextcon#challenge-2). Meko is the context layer.

[Watch the captioned demo](demo/Never-Solve-It-Twice.mp4) · [See the new measurements](eval/results/phase3/measurements.md) · [Read the benchmark protocol](docs/phase-3.md)

**All data is synthetic.** Bramblecote Foods has an ERP (SQL Server) → GCS → BigQuery pipeline, 45 benchmark tickets, two separate demo tickets, nine knowledge documents and a simulated pipeline the agents can inspect.

## Try the dashboard

From the repository root, run the following commands. Ticket replay and Benchmark work without API keys.

```bash
python -m pip install -r requirements.txt
python -m streamlit run app/dashboard.py
```

Follow **Learn → Reuse → Exception**. A specialist diagnoses a missing inventory day on T-002. On T-024 the US resolver reuses the fix. On T-033 an export arrived at 08:19 UTC, well before the 11:00 cutoff, but its folder lacked the `dt=` prefix. Waiting longer would still leave the dashboard blank. Compare the original proposal with today's simulator checks. **Try A** and **Try B** let you test the condition on unseen reports.

**Live desk** runs the agents with your API keys. Create a separate demo datapack there, then review T-002, T-024, T-033, H-001 and H-002 in that order. New proposals are pending until you decide. **Self-learning** can then check whether a weak search improved. See the [demo walkthrough](docs/phase-2-demo.md) for setup, eligibility rules and what each view proves.

## Results

### December 24 · Phase 3

All 135 evaluations completed. On repeat incidents the shared-memory configuration got nine more proposals right than runbooks alone, used 22% fewer tokens and took 24% less time on average. A model reviewed the synthetic proposals. Timings end at proposal and exclude review and delivery.

| Repeat tickets | Correct | Mean time | Median time | Mean tokens | Mean steps |
|---|---:|---:|---:|---:|---:|
| Meko memory | **22/28** | **28.1 s** | **25.5 s** | **39,078** | **10.2** |
| Runbooks only | 13/28 | 36.8 s | 32.3 s | 50,010 | 13.3 |
| No Meko | 10/28 | 57.2 s | 30.8 s | 56,054 | 16.4 |

The [new trace audit](eval/results/phase3/audit.md) verified all 17 approved reuses. Nine transferred a fix between agents, six used simulated corrections and two came from the same agent. Review caught three invalid or incorrect reuse attempts. The US resolver reused the specialist’s T-005 fix on T-014 in five steps and 25.3 seconds. The new T-024 went to the specialist and received no reuse credit.

Meko returned HTTP 500 during provisioning. We used an existing test index, verified all nine document checksums and restricted prompts to reviewed fixes from this run. Earlier memories could still occupy search positions. The no-Meko mean includes a 785-second model request sequence on T-034. See [all results](eval/results/phase3/measurements.md), [decision records](eval/results/phase3/decisions.json) and [limitations](docs/phase-3.md).

### December 21 · Recorded replay

The [Meko trace audit](eval/results/report-full-20261221T142907/audit.md) matched all 22 approved reuses to the exact text of a reviewed fix returned by Meko. Sixteen ranked below the first three memories. In a [separate live search](eval/results/inventory-probe.json) for an unseen report, the late-file remedy ranked 15th and the correct folder exception ranked 25th. That search tested retrieval and pipeline evidence only.

**Historical benchmark, December 21, 2026.** These figures predate the fixes to the simulator, retrieval checks and review flow. The saved runs measure proposals graded by a model. The tools are read-only, and timing ends when a proposal is ready.

45 tickets were replayed in the same order through three configurations using the same model (`claude-haiku-5-5`), tools and effort settings. The supplied context and routing differ.

- **none:** no Meko.
- **kb:** Meko knowledge base only (`knowledgebase_search`), no memory, nothing written.
- **full:** `context_search` over memory, knowledge base and past tickets, plus the approval-gated write-back.

**Repeat tickets** (28 of the 45: the same root cause as an earlier ticket, in new words):

| | Meko memory (full) | Runbooks only (kb) | No Meko (none) |
|---|---|---|---|
| Correct fixes | **23/28** | 13/28 | 7/28 |
| Tool steps per ticket | **9.0** | 12.8 | 16.5 |
| LLM calls per ticket | **5.3** | 6.3 | 8.1 |
| Tokens per ticket | **43.7k** | 45.2k | 60.7k |
| Wall time per ticket | 37.0 s | 30.1 s | 30.6 s |
| Cost per correct fix | **$0.0061** | $0.0096 | $0.0196 |

**First-time against repeat** within each configuration

| | Meko memory: first → repeat | Runbooks only: first → repeat |
|---|---|---|
| Tool steps | 15.8 → **9.0** (-43%) | 14.1 → 12.8 (-9%) |
| Tokens | 69.1k → **43.7k** (-37%) | 47.7k → 45.2k (-5%) |
| Wall time | 45.7 s → **37.0 s** (-19%) | 34.8 s → 30.1 s (-14%) |
| Correct | 5/10 → **23/28** | 4/10 → 13/28 |

**22 approved reuses from 26 proposals citing a fix.** Eight came from another agent, 13 from simulated reviewer corrections and one from the same agent. For example, `resolver_us` reused FIX-002 from the specialist's T-002 on T-024. On T-033 the EU resolver ruled out the same fix because the file arrived on time in the wrong folder.

Full report: [eval/results/report-full-20261221T142907/summary.md](eval/results/report-full-20261221T142907/summary.md) (per-ticket CSV, every reuse, three charts).

![Effort per ticket](eval/results/report-full-20261221T142907/effort_first_vs_repeat.png)

### How we got there: measure, find, fix

The first full evaluation ([report](eval/results/report-full-20261221T121454/summary.md)) got 27/28 repeats right but used **41% more tokens** than runbooks only. The cause, measured on a live search: every saved fix Meko returned (about 10 of 23) went into every request, and any saved fix, even for another kind of incident, sent first-time tickets through an 8-step fix check before the specialist. Now triage sees every fix in short form, and the other agents get in full only the fixes for the incident family triage identified. Tokens on repeats fell from 63.6k to 43.7k, cost per ticket against runbooks only from +45% to +12%. Details in [docs/architecture.md §8](docs/architecture.md).

### Limits, honestly

- **One run per configuration.** Context selection changed between the 27/28 and 23/28 runs. Three of the five repeat misses in the latter cited the right fix but omitted steps.
- **A model stands in for the reviewer** in the evaluation: a judge compares each proposal with the ticket's reference fix. A person reviews on the approval page.
- **Tradeoff on repeats.** Compared with runbooks alone, full Meko took 23% longer and cost 12% more per ticket. Agent spend per correct proposal fell 37%.
- **Near-miss tickets** (look like an earlier incident, different root cause): 5/7 in full and kb alike, no wrong reuse in the latest run.

## How it works

```mermaid
flowchart TD
    T["New ticket"] --> S["Meko context_search<br/>saved fixes, observations,<br/>runbook chunks, past tickets"]
    S --> TR["Triage<br/>incident family, error signature,<br/>which saved fixes apply"]
    S --> I["Inventory checks<br/>date, sensor, partition, file path and arrival"]
    I -->|"eligible reviewed fix"| V["Resolver adapts the fix to fresh evidence"]
    I -->|"no verified match"| N
    V -->|"high confidence and matching citation"| P
    V -->|"uncertain match"| N
    TR -->|"a saved fix matches"| R["Resolver on shift (eu or us)<br/>checks the fix with pipeline tools"]
    TR -->|"nothing matches"| N["Resolver or specialist<br/>full diagnosis"]
    R -->|"fix doesn't apply"| N
    R --> P["Proposal, pending in the store"]
    N --> P
    P --> H{"Reviewer"}
    H -->|"approved, new fix"| MA["Meko memory_add"]
    H -->|"approved, reused fix"| RC["Reuse counted, nothing re-saved"]
    H -->|"rejected or escalated"| HF["The person's fix, memory_add"]
    MA --> W["Meko artifact_put (RCA report)<br/>conversation_add_message<br/>track_token_usage"]
    RC --> W
    HF --> W
```

- **Search before solving.** The orchestrator, not the model, makes the first Meko call on every ticket, so it can't be skipped.
- **Two shifts, so repeats cross agents.** A ticket goes to `resolver_eu` or `resolver_us` by its timestamp; novel or unclear tickets go to the `specialist`. All of them read and write the same datapack.
- **Nothing unapproved reaches shared memory.** Meko memory is shared by every agent the moment it's written, so proposals wait in a local store and Meko gets the memory, report and conversation turn only after the decision.
- **Learning from people.** Reviewers supply the corrected family, symptom, fix and lesson. Only the evaluation runner uses reference solutions. It labels simulated corrections in memory metadata.
- **Verified reuse.** The desk checks the current Meko hit against an earlier reviewed fix in the selected datapack. Only a fix supplied to the final agent can earn reuse credit. Unverified citations require a correction or another attempt.

## How Meko is used

| Meko feature | What we do with it |
|---|---|
| Datapack | A fresh one per evaluation (`nsit-eval-<date>-<hex>`), so memory starts empty |
| Knowledge base | 9 runbooks and policies, uploaded and indexed per datapack; searched by the `kb` arm and inside `context_search` |
| `context_search` | First call on every ticket: memory, knowledge base and past tickets in one search |
| Memory (`memory_add`) | Approved fixes, labeled with `fix_id`, incident family, who learned it and who approved it. Meko's own observations from logged tickets are passed to agents as background |
| Conversations | One thread per ticket; the ticket as input, the proposal and decision as output, with plan and reasoning |
| Artifacts (`artifact_put`) | A root-cause report for every ticket |
| Decision trace (REST) | On the approval page: the memories and runbook chunks a turn used, with the applied fix marked |
| Self-learning | Inspect quality, weak searches and shortfalls. Explicitly replay a query after a live review. |
| `track_token_usage` | Real LLM tokens per ticket, against its logged turn |
| Collective memory (`memory_promote`) | Fixes reused and approved again are promoted after a measured run ([eval/promote.py](eval/promote.py)) |

Meko behaviour we verified and designed around (shared memory across agents, extraction from turn input only, no relevance floor on memory hits, no de-duplication, what promotion does to recall) is in [docs/architecture.md](docs/architecture.md). The 49 Meko MCP tools are listed in [MEKO_MCP_TOOLS.md](MEKO_MCP_TOOLS.md).

## Setup

You need Python 3.14 (developed and tested on it), a [Meko Cloud](https://cloud.mekodata.ai) account and an [Anthropic API](https://console.anthropic.com) key.

```bash
pip install -r requirements.txt
cp .env.example .env        # then put your MEKO_API_KEY and ANTHROPIC_API_KEY in .env
```

Check the setup (no API spend):

```bash
python eval/validate_data.py      # dataset checks; prints OK
python tests/test_orchestrator.py # offline tests with stub agents and a fake Meko
python tests/test_phase1.py       # offline review, recovery, Streamlit and simulator checks
python tests/test_phase2.py       # offline inventory, dashboard and self-learning tests
python tests/test_phase3.py       # trace provenance, retrieval isolation and comparison checks
python eval/audit.py              # check all recorded reuses offline and regenerate the audit
python meko_client.py             # Meko smoke test: connects, counts the tools, lists your datapacks
```

## Running

**Evaluation.** Creates a fresh datapack, uploads the knowledge base, and runs the arms. `--budget-usd` stops the run before the next ticket once agents and judge have spent that much.

```bash
python eval/run.py --arms none,kb,full --tickets dev --budget-usd 0.5   # 10-ticket subset, about $0.15
python eval/run.py --arms none,kb,full --tickets all --budget-usd 2.0   # all 45 tickets, about $0.85
python eval/report.py                                                   # table, CSV and charts for the latest run
```

The knowledge-base upload goes to a presigned S3 URL, so the machine needs to reach `s3.amazonaws.com`. Check creation quota before starting. A fresh evaluation uses one datapack. The stop threshold is checked between tickets and includes the judge.

**Standalone approval page.** This entry point writes to the evaluation store and the selected evaluation datapack. Use the dashboard for an isolated demo. Review the Meko hits, triage and proposal, then approve, reject, or escalate with your own fix. **Show Meko's decision trace** shows what the turn used.

```bash
python -m streamlit run app/approve.py
```

**Interrupted writes.** Use **Resume saved decision** in the selected datapack. For an interrupted evaluation, run `python eval/run.py --resume-run <run-id> --budget-usd 2.0` to resume one arm. Its saved spend counts toward the budget. A review is recorded once, and retries resume from the last saved operation. See [recovery details](docs/architecture.md#recovering-a-decision) for uncertain acknowledgements.

**Promotion.** After a measured run, promote fixes that were reused and approved again. This is one-way, and a promoted fix leaves the agents' recall in that datapack.

```bash
python eval/promote.py --run <full run id>           # list the candidates
python eval/promote.py --run <full run id> --apply   # promote them
```

## Repository layout

```
agents.py           LLM agents: triage, resolver, specialist, judge (Claude Messages API, structured output)
orchestrator.py     Desk: search, triage, route, resolve, approval gate, write-back to Meko
pipeline_sim.py     15 simulated read-only pipeline tools (Airflow, BigQuery, GCS, ERP) the agents call
inventory.py        Evidence checks and reusable inventory conditions
store.py            SQLite store: runs, proposals, decisions, fixes, per-ticket results
writeback.py        Delivery checkpoints and recovery for reviewed decisions
meko_client.py      Thin MCP client for Meko
app/approve.py      Streamlit approval page
app/dashboard.py    Offline replay, benchmark, isolated live desk and Meko Self-learning
eval/               run.py, report.py, promote.py, validate_data.py; results/ holds the store and reports
data/               knowledge/ (9 docs), tickets/ (45 tickets, reference fixes), fixtures/ (simulated world)
docs/               architecture.md: design, Meko findings, evaluation method
tests/              offline orchestrator tests
```

Dataset format and the simulated tool contract: [data/README.md](data/README.md).
