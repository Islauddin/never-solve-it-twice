# Never Solve It Twice

A multi-agent support desk for data-pipeline incidents that learns from every approved fix. Agents search [Meko](https://mekodata.ai) before they work a ticket, reuse fixes other agents (or people) learned, and only fixes a reviewer approves become shared memory.

Built for ContextCon by YugabyteDB, [Challenge 02: Agentic support](https://www.hackerearth.com/lp/challenges/contextcon#challenge-2). Meko is the context layer.

**All data is synthetic:** a fictional company (Bramblecote Foods) with an ERP (SQL Server) → GCS → BigQuery pipeline, 45 tickets, 9 runbooks and a simulated pipeline the agents can inspect.

## Results

45 tickets, replayed in the same order through three arms that share the same model (`claude-haiku-5-5`), prompts, tools and effort levels. Only the context changes:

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

**First-time against repeat**, within each arm. Only shared memory makes the second occurrence cheaper:

| | Meko memory: first → repeat | Runbooks only: first → repeat |
|---|---|---|
| Tool steps | 15.8 → **9.0** (-43%) | 14.1 → 12.8 (-9%) |
| Tokens | 69.1k → **43.7k** (-37%) | 47.7k → 45.2k (-5%) |
| Wall time | 45.7 s → **37.0 s** (-19%) | 34.8 s → 30.1 s (-14%) |
| Correct | 5/10 → **23/28** | 4/10 → 13/28 |

**Agents reuse each other's fixes:** 26 reuses, 24 of them of a fix learned by a different agent or by a person. For example, `resolver_eu` fixed T-013 (a late file) with FIX-002, which the `specialist` had learned on T-002; `resolver_eu` fixed T-019 (BigQuery rate limit) with FIX-009, which a person wrote when the agent's own proposal was turned down.

Full report: [eval/results/report-full-20261221T142907/summary.md](eval/results/report-full-20261221T142907/summary.md) (per-ticket CSV, every reuse, three charts).

![Effort per ticket](eval/results/report-full-20261221T142907/effort_first_vs_repeat.png)

### How we got there: measure, find, fix

The first full evaluation ([report](eval/results/report-full-20261221T121454/summary.md)) got 27/28 repeats right but used **41% more tokens** than runbooks only. The cause, measured on a live search: every saved fix Meko returned (about 10 of 23) went into every request, and any saved fix, even for another kind of incident, sent first-time tickets through an 8-step fix check before the specialist. Now triage sees every fix in short form, and the other agents get in full only the fixes for the incident family triage identified. Tokens on repeats fell from 63.6k to 43.7k, cost per ticket against runbooks only from +45% to +12%. Details in [docs/architecture.md §8](docs/architecture.md).

### Limits, honestly

- **One run per arm.** 27/28 in the first run against 23/28 in the second is within run-to-run variation (Fisher p = 0.19). In 3 of the 5 misses the agent applied the right fix but left out a step.
- **A model stands in for the reviewer** in the evaluation: a judge compares each proposal with the ticket's reference fix. A person reviews on the approval page.
- **Wall time is higher with Meko:** its calls add 3-6 s per ticket.
- **Near-miss tickets** (look like an earlier incident, different root cause): 5/7 in full and kb alike, no wrong reuse in the latest run.

## How it works

```mermaid
flowchart TD
    T["New ticket"] --> S["Meko context_search<br/>saved fixes, observations,<br/>runbook chunks, past tickets"]
    S --> TR["Triage<br/>incident family, error signature,<br/>which saved fixes apply"]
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
- **Learning from people.** When a reviewer rejects a proposal or handles an escalation, their fix (with a "next time..." lesson) is saved, and agents reuse it like any other.
- **Every reuse is traceable.** Each fix carries a `fix_id` in its memory metadata and text. Meko's decision trace for a ticket's turn shows which fix was retrieved.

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
python meko_client.py             # Meko smoke test: connects, counts the tools, lists your datapacks
```

## Running

**Evaluation.** Creates a fresh datapack, uploads the knowledge base, and runs the arms. `--budget-usd` stops the run before the next ticket once agents and judge have spent that much.

```bash
python eval/run.py --arms none,kb,full --tickets dev --budget-usd 0.5   # 10-ticket subset, about $0.15
python eval/run.py --arms none,kb,full --tickets all --budget-usd 2.0   # all 45 tickets, about $0.85
python eval/report.py                                                   # table, CSV and charts for the latest run
```

The knowledge-base upload goes to a presigned S3 URL, so the machine needs to reach `s3.amazonaws.com`. Meko's free plan allows 5 datapacks in all, and each evaluation uses one.

**Approval page.** Pick an evaluation datapack and a ticket, run the agents (about $0.005-0.01), review the Meko hits, triage and proposal, then approve, reject, or escalate with your own fix. Only then does Meko get the memory, report and conversation turn. **Show Meko's decision trace** shows what the turn used.

```bash
python -m streamlit run app/approve.py
```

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
store.py            SQLite store: runs, proposals, decisions, fixes, per-ticket results
meko_client.py      Thin MCP client for Meko
app/approve.py      Streamlit approval page
eval/               run.py, report.py, promote.py, validate_data.py; results/ holds the store and reports
data/               knowledge/ (9 docs), tickets/ (45 tickets, reference fixes), fixtures/ (simulated world)
docs/               architecture.md: design, Meko findings, evaluation method
tests/              offline orchestrator tests
```

Dataset format and the simulated tool contract: [data/README.md](data/README.md).
