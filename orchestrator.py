"""Runs one ticket end to end for one arm and records it.

Arms: "none" (no Meko), "kb" (knowledge base only, no writes), "full" (context_search, then the
approval-gated write-back). See docs/architecture.md, sections 3 and 6.
"""
import base64
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import agents
from agents import Usage
from pipeline_sim import PipelineSim, render

FIXES = json.loads((Path(__file__).resolve().parent / "data/tickets/fixes.json").read_text(encoding="utf-8"))
CONVERSATION_HIT_DISTANCE = 0.5


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ticket_text(t):
    """What agents see: the visible fields only."""
    return f"{t['ticket_id']} from {t['reporter']} via {t['channel']}, {t['created_at']}\nSubject: {t['subject']}\n\n{t['body']}"


def shift_agent(t):
    return "resolver_eu" if int(t["created_at"][11:13]) < 12 else "resolver_us"


def is_fix(m):
    return bool((m.get("metadata") or {}).get("fix_id"))


def format_context(memory=(), kb=(), conversation=(), compact=False):
    """Every curated fix passed in (it has a fix_id); at most 3 memories Meko extracted itself, 4 KB chunks,
    3 earlier tickets. compact keeps a fix's general part (signature and lesson) and drops "This case: ..."."""
    fixes = [m for m in memory if is_fix(m)]
    other = [m for m in memory if m not in fixes][:3]
    kb, conversation = list(kb)[:4], list(conversation)[:3]
    parts = []
    if fixes:
        parts.append("<known_fixes>\n" + "\n".join(
            f"- {m['metadata']['fix_id']} (learned by {m['agent_id']}, approved by {m['metadata'].get('approved_by')}, "
            f"match score {m['score']:.2f}): {m['memory'].split(' This case:')[0] if compact else m['memory']}"
            for m in fixes) + "\n</known_fixes>")
    if other:
        parts.append("<past_observations note=\"facts noted from earlier tickets, not approved fixes\">\n"
                     + "\n".join(f"- {m['memory']}" for m in other) + "\n</past_observations>")
    if kb:
        parts.append("<documentation>\n" + "\n\n---\n\n".join(c["chunk_text"][:2500] for c in kb) + "\n</documentation>")
    if conversation:
        parts.append("<earlier_tickets>\n" + "\n".join(f"- {str(h.get('content', h))[:800]}" for h in conversation) + "\n</earlier_tickets>")
    return "\n\n".join(parts) or "(Nothing relevant in the desk's memory or documentation.)"


class Desk:
    """propose() searches and resolves a ticket and stores the proposal as pending; decide() records the
    reviewer's decision and, in the full arm, writes back to Meko. handle() is the eval: the judge decides."""

    def __init__(self, arm, run_id, store, meko=None, fix_prefix="FIX"):
        assert arm in ("none", "kb", "full") and (meko or arm == "none")
        self.arm, self.run_id, self.store, self.meko, self.fix_prefix = arm, run_id, store, meko, fix_prefix
        self.datapack_id = meko.defaults.get("datapack_id") if meko else None
        self.meko_calls = self.meko_ms = 0
        self.last_message_id = None  # the Meko turn the last decision logged; its decision trace shows what was used

    def _meko(self, tool, **args):
        self.meko_calls += 1
        start = time.perf_counter()
        try:
            return self.meko.call(tool, **args)
        finally:
            self.meko_ms += int((time.perf_counter() - start) * 1000)

    def _context(self, t, conv):
        """Search before solving. Returns (text for the agents, search result or {})."""
        query = f"{t['subject']}\n{t['body']}"[:2000]
        if self.arm == "none":
            return "(The desk has no shared memory or documentation.)", {}
        if self.arm == "kb":
            return format_context(kb=self._meko("knowledgebase_search", query=query, conversation_id=conv, limit=4)["results"]), {}
        # Meko extracts an observation from every logged ticket, and those outscore the curated fixes: in the live
        # test the reused fix came 10th of 10. A wide limit keeps the fixes in reach as tickets pile up. Triage
        # sees every fix returned, in short form; propose() then gives the other agents only the relevant ones.
        res = self._meko("context_search", query=query, conversation_id=conv, agent_id="triage", limit=25,
                         conversation_hit_distance=CONVERSATION_HIT_DISTANCE)
        r = res["results"]
        return format_context(r["memory"], r["knowledge_base"], r["conversation"]["hits"], compact=True), res

    def propose(self, t):
        """Search before solving, triage, resolve. Stores the proposal as pending; returns the case for decide()."""
        usage, sim = Usage(), PipelineSim(t)
        self.meko_calls, self.meko_ms, agent, text = 0, 0, shift_agent(t), ticket_text(t)
        start = time.perf_counter()
        conv = uuid.uuid4().hex
        if self.arm == "full":
            conv = self._meko("conversation_create", agent_id=agent, title=f"{t['ticket_id']}: {t['subject']}",
                              metadata=json.dumps({"ticket_id": t["ticket_id"], "run_id": self.run_id}))["id"]
        context, search = self._context(t, conv)
        tri = agents.triage(text, context, usage)
        # The other agents get, in full, only the fixes in triage's family or that triage says apply (at most 3, best
        # first), plus the best-scoring fix in case triage misread a vague ticket. In the final evaluation every
        # returned fix went to every request: about 10 of them, 13.4k tokens a request against 7.2k with runbooks only.
        r = search.get("results", {})
        curated = sorted((m for m in r.get("memory", []) if is_fix(m)), key=lambda m: -m["score"])
        applies = {k["fix_id"] for k in tri["known_fixes"] if k["applies"]}
        matched = [m for m in curated if m["metadata"].get("family") == tri["family"] or m["metadata"]["fix_id"] in applies][:3]
        if r:
            shown = matched + [m for m in curated[:1] if m not in matched]
            context = format_context(shown + [m for m in r["memory"] if not is_fix(m)], r["knowledge_base"], r["conversation"]["hits"])
        brief = f"{context}\n\n<triage>\n{json.dumps(tri, indent=1)}\n</triage>"
        if matched:
            # Known-fix lane: the resolver checks the matching fixes first, on a short budget, with only those fixes
            # and triage's read as context (the tools give it the rest). Triage can't verify from ticket text alone,
            # so a vague ticket mustn't hide a matching fix. If none applies, the specialist takes over with the
            # full context and the resolver's notes. A fix of another family no longer opens the lane: in the final
            # evaluation that sent 7 of 10 first-time tickets through 8 wasted resolver steps.
            known_brief = f"{format_context(matched)}\n\n<triage>\n{json.dumps(tri, indent=1)}\n</triage>"
            route, prop = "resolver", agents.resolve(agent, text, known_brief, sim, usage, max_steps=8)
            if not prop["reused_fix_id"].strip() and prop["confidence"] != "high":
                route = "resolver>specialist"
                prop = agents.resolve("specialist", text, f"{brief}\n\n<resolver_notes>\n{json.dumps(prop, indent=1)}\n</resolver_notes>",
                                      sim, usage, specialist=True)
        elif tri["route"] == "investigate":
            route, prop = "specialist", agents.resolve("specialist", text, brief, sim, usage, specialist=True)
        else:
            route, prop = "resolver", agents.resolve(agent, text, brief, sim, usage)
        handler = "specialist" if route.endswith("specialist") else agent
        wall_ms, path_meko_ms = int((time.perf_counter() - start) * 1000), self.meko_ms  # write-back comes later, untimed

        # A reused fix is looked up in the fixes learned in this datapack (an eval's full arm, or a live session in it).
        reused_id = prop["reused_fix_id"].strip()
        reused = self.store.query("SELECT f.* FROM fixes f JOIN runs r ON r.run_id = f.run_id WHERE r.datapack_id = ? AND f.fix_id = ?",
                                  (self.datapack_id, reused_id)) if reused_id and self.arm == "full" else []
        case = {"ticket": t, "conv": conv, "agent": agent, "handler": handler, "route": route, "triage": tri, "proposal": prop,
                "reused": reused[0] if reused else None, "usage": usage, "steps": sim.steps, "wall_ms": wall_ms,
                "meko_ms": path_meko_ms, "meko_calls": self.meko_calls, "search": search,
                "proposal_id": f"{self.run_id}:{t['ticket_id']}"}
        self.store.upsert("proposals", {"proposal_id": case["proposal_id"], "run_id": self.run_id, "ticket_id": t["ticket_id"],
                                        "agent_id": handler, "triage": json.dumps(tri), "proposal": json.dumps(prop),
                                        "conversation_id": conv, "route": route, "root_cause": prop["root_cause"],
                                        "actions": json.dumps(prop["actions"]), "reused_fix_id": reused_id or None,
                                        "escalate_to": prop["escalate_to"] or None, "confidence": prop["confidence"],
                                        "status": "pending", "created_at": now()})
        return case

    def decide(self, case, decision, human_fix=None, decided_by="on-call engineer", note=""):
        """Record the reviewer's decision: approved (the proposal as it stands), rejected or escalated (with the
        human's fix). In the full arm, write back to Meko. Returns the fix id learned or reused, or None."""
        assert decision in ("approved", "rejected", "escalated") and (human_fix or decision == "approved")
        t = case["ticket"]
        self.store.execute("UPDATE proposals SET status = ? WHERE proposal_id = ?", (decision, case["proposal_id"]))
        self.store.upsert("decisions", {"proposal_id": case["proposal_id"], "decided_by": decided_by, "decision": decision,
                                        "fix_text": human_fix, "note": note, "decided_at": now()})
        if self.arm != "full":
            return None
        wrong_reuse = bool(case["reused"]) and decision != "approved"
        return self._write_back(t, case["conv"], case["agent"], case["handler"], case["triage"], case["proposal"], decision,
                                case["reused"], wrong_reuse, human_fix, case["usage"])

    def handle(self, t, occurrence):
        """The eval: propose, let the judge decide against the reference fix, record the metrics."""
        case, judge_usage = self.propose(t), Usage()
        tri, prop, reused, usage, search = case["triage"], case["proposal"], case["reused"], case["usage"], case["search"]
        reused_id, handler, agent = prop["reused_fix_id"].strip(), case["handler"], case["agent"]
        params = dict(t["params"], ds_nodash=t["params"]["ds"].replace("-", ""))
        fix = FIXES[t["fix_key"]]
        reference = render({k: fix[k] for k in ("root_cause", "required_actions", "wrong_actions", "escalate_to")}, params)
        verdict = agents.judge(prop, reference, judge_usage)
        wrong_reuse = bool(reused) and reused["fix_key"] != t["fix_key"]
        correct = verdict["fix_correct"] and not wrong_reuse
        # A correct proposal is approved and learned as the agent's, escalation or not. Otherwise a human
        # supplies the fix: after an escalation the agent asked for, or after rejecting the proposal.
        escalated = bool(prop["escalate_to"].strip())
        decision = "approved" if correct else "escalated" if escalated else "rejected"
        human_fix = render(fix["human_note"], params) if decision != "approved" else None
        self.decide(case, decision, human_fix, "judge (simulated reviewer)", verdict["note"])
        route, wall_ms, path_meko_ms = case["route"], case["wall_ms"], case["meko_ms"]

        top_memory = max((m["score"] for m in search.get("results", {}).get("memory", [])), default=None)
        row = {"run_id": self.run_id, "ticket_id": t["ticket_id"], "arm": self.arm, "family": t["family"], "fix_key": t["fix_key"],
               "occurrence": occurrence, "first_time": int(occurrence == 1 and not t["near_miss"]), "near_miss": int(t["near_miss"]),
               "shift": agent, "agent_id": handler, "route": route, "wall_ms": wall_ms,
               "input_tokens": usage.input_tokens, "cache_read_tokens": usage.cache_read_tokens,
               "cache_write_tokens": usage.cache_write_tokens, "output_tokens": usage.output_tokens,
               "llm_calls": usage.llm_calls, "tool_steps": case["steps"], "meko_calls": case["meko_calls"],
               "cost_usd": round(usage.cost_usd, 5), "judge_cost_usd": round(judge_usage.cost_usd, 5),
               "llm_ms": usage.llm_ms, "meko_ms": path_meko_ms,
               "reused_fix_id": reused_id or None, "reused_from_agent": reused["learned_by"] if reused else None,
               "cross_agent": int(bool(reused) and reused["learned_by"] != handler),
               "match_quality": search.get("match_quality"), "top_memory_score": top_memory,
               "fix_correct": int(correct), "wrong_reuse": int(wrong_reuse), "escalated": int(escalated),
               "decision": decision, "judge_note": verdict["note"]}
        self.store.upsert("ticket_results", row)
        return row

    def _write_back(self, t, conv, agent, handler, tri, prop, decision, reused, wrong_reuse, human_fix, usage):
        """Meko writes happen only after the decision, and a memory only for a new approved fix."""
        if decision == "approved" and reused and not wrong_reuse:
            fix_id = reused["fix_id"]
            self.store.upsert("fixes", {"run_id": reused["run_id"], "fix_id": fix_id, "times_reused": reused["times_reused"] + 1})
        else:
            fix_id = f"{self.fix_prefix}-{t['ticket_id'][2:]}"
            learned_by, approved_by = ("human", "on-call engineer") if human_fix else (handler, "reviewer")
            # The lesson is the general rule another agent can apply to a different table or column;
            # a human's note carries one too ("next time...").
            # Filed under the family the diagnosis showed (the human's label for a human fix), not triage's first guess.
            family = FIXES[t["fix_key"]]["family"] if human_fix else prop["family"]
            lesson = FIXES[t["fix_key"]]["lesson"] if human_fix else prop["lesson"]
            body = human_fix or f"Root cause: {prop['root_cause']} Fix: {' '.join(prop['actions'])}"
            text = f"Fix {fix_id} ({family}): {tri['signature']}. Lesson: {lesson} This case: {body}"
            added = self._meko("memory_add", conversation_id=conv, agent_id=learned_by, text=text, metadata=json.dumps(
                {"fix_id": fix_id, "family": family, "ticket_id": t["ticket_id"], "approved_by": approved_by, "run_id": self.run_id}))
            self.store.upsert("fixes", {"run_id": self.run_id, "fix_id": fix_id, "fix_key": t["fix_key"], "family": family,
                                        "source_ticket_id": t["ticket_id"], "learned_by": learned_by,
                                        "memory_id": added["results"][0]["id"], "text": text, "times_reused": 0})

        rca = (f"# RCA {t['ticket_id']}: {t['subject']}\n\n**Handled by:** {handler}  \n**Decision:** {decision}  \n"
               f"**Fix id:** {fix_id}\n\n## Root cause\n{prop['root_cause']}\n\n## Proposed actions\n"
               + "\n".join(f"- {a}" for a in prop["actions"]) + "\n\n## Evidence\n" + "\n".join(f"- {e}" for e in prop["evidence"])
               + (f"\n\n## Fix applied by a human\n{human_fix}\n" if human_fix else "\n"))
        self._meko("artifact_put", conversation_id=conv, agent_id=handler, filename=f"rca-{t['ticket_id']}.md",
                   content_type="text/markdown", content_base64=base64.b64encode(rca.encode()).decode())

        output = (f"Proposal by {handler}: root cause: {prop['root_cause']} Actions: {' '.join(prop['actions'])}\n"
                  f"Decision: {decision}." + (f" Fix applied by a human: {human_fix}" if human_fix else "") + f" Fix id: {fix_id}.")
        msg = self._meko("conversation_add_message", conversation_id=conv, agent_id=agent, input=ticket_text(t), output=output,
                         plan=["Search Meko before solving.", f"Diagnose with {handler}.", f"Record the {decision} fix {fix_id}."],
                         reasoning=" ".join(prop["evidence"])[:1500] or prop["root_cause"],
                         metadata=json.dumps({"ticket_id": t["ticket_id"], "fix_id": fix_id, "reused_fix_id": prop["reused_fix_id"] or None,
                                              "decision": decision, "run_id": self.run_id}))
        self._meko("track_token_usage", conversation_id=conv, name="LLM Response", model=agents.MODEL, message_id=msg["message_id"],
                   input_tokens=usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens, output_tokens=usage.output_tokens)
        self.last_message_id = msg["message_id"]
        return fix_id
