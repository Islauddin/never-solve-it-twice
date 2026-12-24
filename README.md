# Never Solve It Twice

A multi-agent support desk for data-pipeline incidents that learns from every approved fix. Before an agent works a ticket, it searches [Meko](https://mekodata.ai) for fixes that other agents, or people, have already found. Only fixes a reviewer approves become shared memory, and every reuse traces back to the ticket, the agent and the Meko memory it came from.

Built for ContextCon by YugabyteDB, [Challenge 02: Agentic support](https://www.hackerearth.com/lp/challenges/contextcon#challenge-2). Meko is the context layer.

**Demo video:** [captioned walkthrough](demo/Never-Solve-It-Twice.mp4)

**All data is synthetic.** Bramblecote Foods, a fictional company, runs an ERP (SQL Server) → GCS → BigQuery pipeline. The repo has 45 benchmark tickets in 10 incident families, 9 knowledge documents and 15 simulated, read-only pipeline tools.

## Results

We replayed the same 45 tickets, in the same order, through three configurations of the same agents (model `claude-haiku-5-5`, same tools, same effort settings):

- **No Meko:** the agents and their pipeline tools.
- **Runbooks only:** Meko knowledge-base search, no memory.
- **Meko memory:** `context_search` over memory and knowledge, plus the approval-gated write-back.

28 tickets are **repeats**: the same root cause as an earlier ticket, reported in new words, often to the other shift. These are the results of the latest run, on December 24:

| Repeat tickets (28) | Meko memory | Runbooks only | No Meko |
|---|---:|---:|---:|
| Correct fixes | **22** | 13 | 10 |
| Tool steps per ticket | **10.2** | 13.3 | 16.4 |
| Tokens per ticket | **39,078** | 50,010 | 56,054 |
| Time to proposal, mean / median | **28.1 s / 25.5 s** | 36.8 s / 32.3 s | 57.2 s / 30.8 s |
| Model cost per correct fix | **$0.0052** | $0.0099 | $0.0134 |

- **Better and cheaper than runbooks alone.** Meko memory got 9 more repeats right, with 22% fewer tokens, 24% fewer steps and 24% less time.
- **Repeats got faster.** With Meko memory, a repeat took 26% less time and 24% fewer tokens than a first occurrence (28.1 s against 38.2 s; 39,078 against 51,295 tokens).
- **Fixes crossed agents.** 17 reused fixes were approved: 9 learned by a different agent, 6 from reviewer corrections and 2 by the same agent.
  - Example: on T-019, `resolver_eu` reused the rate-limit fix the specialist learned on T-009, in a family with no runbook. It took 7 tool steps and 22.7 s. Runbooks only and No Meko both got it wrong after 13 steps.
- **No wrong reuse on look-alikes.** These 7 tickets share a symptom with an earlier ticket but have a different cause; 6 of the 7 were correct. Elsewhere, review blocked 3 invalid citations.
- Across all 45 tickets: 34 correct with Meko memory, 24 with runbooks only, 18 with No Meko.
- The No Meko mean time includes one 785-second ticket (T-034), so compare medians.

![Effort per ticket, first-time against repeat](eval/results/phase3/effort_first_vs_repeat.png)

The evidence:
- [All measurements](eval/results/phase3/measurements.md) and [per-ticket results](eval/results/phase3/results.csv).
- [The 45 review decisions](eval/results/phase3/decisions.json): which fixes each agent saw, cited or was denied.
- A [trace audit](eval/results/phase3/audit.md) that matches each approved reuse to the exact memory text Meko returned for that ticket.

Method and caveats are in [docs/phase-3.md](docs/phase-3.md) and [Limits](#limits).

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

- **Search before solving.** The orchestrator, not the model, makes the first Meko call on every ticket, so the search can't be skipped.
- **Two shifts, so repeats cross agents.** A ticket goes to `resolver_eu` or `resolver_us` by its timestamp. Novel or unclear tickets go to the `specialist`. All of them read and write the same datapack.
- **Nothing unapproved reaches shared memory.** Meko memory is visible to every agent as soon as it's written. So proposals wait in a local store, and Meko gets the memory, the RCA report and the conversation turn only after the reviewer decides.
- **Learning from people.** A reviewer who rejects a proposal supplies the right fix, its incident family, the symptom and a lesson for the next agent. That becomes a memory, labeled as a person's fix.
- **Verified reuse.** A cited fix earns reuse credit only if it was among the fixes shown to the agent that answered, and if it matches, exactly, a Meko hit for this ticket and an earlier reviewed decision in the same datapack. Any other citation blocks approval.
- **Knowing when not to reuse.** For a missing inventory snapshot, read-only checks (export date, sensor, partition, file path and arrival time) decide whether the late-file fix applies. On T-033 the file arrived on time in the wrong folder, so the desk ruled the old fix out. These conditions are written in code for this one incident type.

## How Meko is used

| Meko feature | What we do with it |
|---|---|
| Datapack | One per evaluation (`nsit-eval-<date>-<hex>`), so memory starts empty |
| Project | "Never Solve It Twice" files the evaluation datapacks and the sandbox in two folders. On December 24, `project_stats` counted 151 conversations, 148 RCA artifacts, 28 knowledge files and 168 context searches across them |
| Knowledge base | 9 runbooks and policies, uploaded and indexed per datapack. The runbooks-only configuration searches them with `knowledgebase_search`; `context_search` includes them |
| `context_search` | First call on every ticket: memory, knowledge base and past tickets in one search |
| Memory (`memory_add`) | Approved fixes, labeled with `fix_id`, incident family, who learned the fix and who approved it. Meko's own observations from logged tickets reach the agents only as background |
| Conversations | One thread per ticket: the ticket as input; the proposal and decision as output, with plan and reasoning |
| Artifacts (`artifact_put`) | A root-cause report for every decided ticket |
| Decision trace (REST) | On the approval page: the memories and runbook chunks a turn used, with the applied fix marked |
| `track_token_usage` | Real LLM tokens per ticket, recorded against its logged turn |
| Learnings → collective memory (`memory_promote`) | After a measured run, fixes that were reused and approved again are promoted ([eval/promote.py](eval/promote.py)): 10 so far, in `nsit-eval-20261221-7bfa` |
| Self-learning | A dashboard view of search quality, weak searches and shortfalls, which can replay a weak query after a review |
| Postgres (AMP) | Not enabled for our account yet (its endpoints return 404); we have asked Meko for access. Until then the desk's records live in SQLite with portable SQL |

[docs/architecture.md](docs/architecture.md) describes the Meko behavior we verified and designed around: memory is shared across agents, memories are extracted from a turn's input only, memory hits have no relevance floor, nothing is deduplicated, and promotion affects recall. The 49 Meko MCP tools are listed in [MEKO_MCP_TOOLS.md](MEKO_MCP_TOOLS.md).

## Try it

### Offline dashboard, no API keys

From the repository root:

```bash
python -m pip install -r requirements.txt
python -m streamlit run app/dashboard.py
```

- **Benchmark** opens on the December 24 run: the three configurations side by side, and each reviewed proposal with the fixes its agent was shown, cited or denied.
- **Ticket replay** steps through the recorded December 21 run:
  - **Learn:** on T-002, the specialist diagnoses a missing inventory day.
  - **Reuse:** on T-024, the US resolver reuses that fix.
  - **Exception:** on T-033 the symptom is the same, but the export landed in a folder without the `dt=` prefix, so waiting longer would never help.
  - **Try A** and **Try B:** test the condition on two unseen reports.

### Live, with your keys

```bash
python -m streamlit run app/approve.py
```

1. Pick a datapack and a ticket, then **Run the agents**. A run costs about $0.005-0.01. L-001 to L-003, at the end of the list, are unseen reports kept outside every benchmark for a live demo.
2. Review what Meko returned, the triage and the proposal.
3. Approve it, reject it with the right fix, or record another team's fix.
4. Meko gets the memory, report and conversation turn only then. **Show Meko's decision trace** shows what the turn used.

The dashboard's **Live desk** does the same in a fresh demo datapack, which needs a free datapack slot in your Meko plan.

## Setup

You need Python 3.14 (developed and tested on it), a [Meko Cloud](https://cloud.mekodata.ai) account and an [Anthropic API](https://console.anthropic.com) key.

```bash
pip install -r requirements.txt
cp .env.example .env        # then put your MEKO_API_KEY and ANTHROPIC_API_KEY in .env
```

Check the setup without spending anything:

```bash
python eval/validate_data.py      # dataset checks; prints OK
python tests/test_orchestrator.py # offline tests with stub agents and a fake Meko
python tests/test_phase1.py       # review, recovery, Streamlit and simulator checks
python tests/test_phase2.py       # inventory, dashboard and self-learning checks
python tests/test_phase3.py       # trace provenance, retrieval isolation and comparison checks
python eval/audit.py              # re-check the recorded December 21 reuses and regenerate their audit
python meko_client.py             # Meko smoke test: connects, counts the tools, lists your datapacks
```

## Running

**Evaluation.** This creates a fresh datapack, uploads the knowledge base, and runs the configurations ("arms") in order. `--budget-usd` stops the run before the next ticket once agents and judge have spent that much.

```bash
python eval/run.py --database .desk/new/store.db --arms none,kb,full --tickets all --budget-usd 1.25
python eval/report.py --database .desk/new/store.db      # table, CSV and charts for that run
```

- The knowledge-base upload goes to a presigned S3 URL, so the machine needs to reach `s3.amazonaws.com`.
- An evaluation uses one datapack, so check your creation quota first.
- `--tickets dev` runs a 10-ticket subset.
- The budget is checked between tickets and includes the judge.

**Interrupted runs.** For an evaluation, run `python eval/run.py --resume-run <run-id> --budget-usd 1.25` to resume one arm. For a live review, use **Resume saved decision** on the approval page. A review is recorded once, and retries resume from the last saved Meko write. [Recovering a decision](docs/architecture.md#recovering-a-decision) covers uncertain acknowledgements.

**Promotion.** After a measured run, promote fixes that were reused and approved again. This is one-way, and a promoted fix leaves the agents' recall in that datapack.

```bash
python eval/promote.py --run <full run id>           # list the candidates
python eval/promote.py --run <full run id> --apply   # promote them
```

## Earlier runs and what we fixed

- **December 21, first full evaluation.** 27 of 28 repeats were correct, but the run used 41% more tokens than runbooks only. Two causes:
  - Every saved fix Meko returned went into every prompt.
  - Any saved fix, even from another incident family, sent first-time tickets through an 8-step check.

  [Report](eval/results/report-full-20261221T121454/summary.md).
- **Rerun of the Meko arm.** Agents now got, in full, only the fixes for the incident family triage identified.
  - Repeats: 23 of 28 correct, with 3% fewer tokens than runbooks only.
  - But 23% slower, and 12% more expensive per ticket.

  [Report](eval/results/report-full-20261221T142907/summary.md), [trace audit](eval/results/report-full-20261221T142907/audit.md). The dashboard's Ticket replay uses this run.
- **December 24, the results above.** Four changes:
  - Triage passes on at most three candidates.
  - A citation counts only after the exact Meko memory and its review record are verified.
  - A verified inventory repeat needs one model call.
  - The simulator's inconsistent partition answers were fixed.

  Repeats: 22 of 28 correct, with 22% fewer tokens and 24% less time than runbooks only.

## Limits

- **One run per configuration.** Three versions scored 27, 23 and 22 of 28 repeats. A difference of a few tickets is within run-to-run noise.
- **A model stands in for the reviewer** in the benchmark. A judge compares each proposal with the ticket's reference fix, and the reference note plays the person's correction (labeled `simulated_reviewer` in Meko). People review on the approval page.
- **The December 24 Meko arm reused a datapack.** Meko returned an internal error when we created a new one.
  - So the run used the existing `nsit-eval-20261221-ab92`, whose 9 indexed documents matched ours by checksum.
  - A filtering client ([eval/scoped.py](eval/scoped.py)) gave the agents only this run's reviewed fixes, and withheld past conversations and Meko's automatic observations.
  - Older memories could still occupy search positions.
- **Inventory checks run only in the Meko configuration.** They are written in code, and 5 of the 45 tickets trigger them. None of those 5 earned reuse credit.
- **Retrieval depends on how a ticket is worded.** In a live rehearsal, an unseen report (L-001) led with the downstream symptom ("revenue mart not updated"). The matching data-quality fix wasn't among Meko's top 25 memories, so the specialist diagnosed it from scratch. The other two unseen reports reused their fixes.
- **Timing ends at the proposal.** Review and the Meko write-back aren't timed. Meko search added about 3 s per repeat.
- **Synthetic incidents, simulated pipeline.** The tools are read-only: agents propose, people act.

## Repository layout

```
agents.py           LLM agents: triage, resolver, specialist, judge (Claude Messages API, structured output)
orchestrator.py     Desk: search, triage, route, resolve, approval gate, write-back to Meko
pipeline_sim.py     15 simulated read-only pipeline tools (Airflow, BigQuery, GCS, ERP) the agents call
inventory.py        Evidence checks and reuse conditions for missing inventory snapshots
store.py            SQLite store: runs, proposals, decisions, fixes, per-ticket results
writeback.py        Delivery checkpoints and recovery for reviewed decisions
meko_client.py      Thin MCP client for Meko
app/                approve.py (approval page), dashboard.py (replay, benchmark, live desk, self-learning)
eval/               run.py, scoped.py, report.py, scorecard.py, audit.py, promote.py, validate_data.py; results/
data/               knowledge/ (9 docs), tickets/ (45 tickets, 2 holdouts, reference fixes),
                    fixtures/ (simulated world), demo/ (2 unseen live-demo tickets)
docs/               architecture.md (design, Meko findings), phase-3.md (evaluation method), phase-2-demo.md
tests/              offline tests with stub agents and a fake Meko
```

The dataset format and the simulated tool contract are in [data/README.md](data/README.md).
