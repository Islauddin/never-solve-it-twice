# Never Solve It Twice

**ContextCon · Challenge 02 · Agentic support**

Support desks solve the same data-pipeline incidents again and again, and each fix stays in one conversation. Never Solve It Twice gives a team of support agents one shared memory in Meko:
- Every ticket starts with a Meko search.
- A resolver checks any matching fix against read-only pipeline evidence.
- A person approves before anything enters shared memory.
- The next shift reuses the approved fix, with a trace back to where it came from.

**Results (December 24: 45 synthetic tickets, three configurations of the same agents).**
- On the 28 repeat tickets, Meko memory got 22 right, against 13 with runbooks only and 10 without Meko. It used 22% fewer tokens and 24% less time than runbooks only.
- With Meko memory, repeats took 26% less time and 24% fewer tokens than first occurrences.
- 9 approved reuses crossed agents.
- None of the 7 look-alike tickets reused a wrong fix.

A model graded the proposals and played the reviewer. The [Limits](../README.md#limits) section covers that and the rest of the setup.

## See it

- **Demo video:** [captioned walkthrough](Never-Solve-It-Twice.mp4)
- **Run it yourself:** [the dashboard](../README.md#try-it) works without API keys.
- **Inspect the evidence:**
  - [December 24 measurements](../eval/results/phase3/measurements.md)
  - [all 45 review decisions](../eval/results/phase3/decisions.json)
  - [trace audit of every approved reuse](../eval/results/phase3/audit.md)
- **Read how it works:** [architecture and Meko findings](../docs/architecture.md), [evaluation method](../docs/phase-3.md).
