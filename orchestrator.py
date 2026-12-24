"""Runs one ticket end to end for one arm and records it.

Arms: "none" (no Meko), "kb" (knowledge base only, no writes), "full" (context_search, then the
approval-gated write-back). See docs/architecture.md, sections 3 and 6.
"""
import base64
import json
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

import agents
from agents import Usage
from inventory import RULES, VERIFY, inspect_inventory, select_fixes, unsafe_wait
from pipeline_sim import PipelineSim, render
from writeback import deliver

CONVERSATION_HIT_DISTANCE = 0.5


@cache
def _evaluation_fixes():
    return json.loads((Path(__file__).resolve().parent / "data/tickets/fixes.json").read_text(encoding="utf-8"))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ticket_text(t):
    """What agents see: the visible fields only."""
    return f"{t['ticket_id']} from {t['reporter']} via {t['channel']}, {t['created_at']}\nSubject: {t['subject']}\n\n{t['body']}"


def shift_agent(t):
    return "resolver_eu" if int(t["created_at"][11:13]) < 12 else "resolver_us"


def is_fix(m):
    return bool((m.get("metadata") or {}).get("fix_id"))


def resolver_brief(context, triage, hits):
    """Keep the decision and the relevant checks, even when triage considered many candidates."""
    ids = {m["metadata"]["fix_id"] for m in hits}
    summary = {**triage, "known_fixes": [k for k in triage["known_fixes"] if k["fix_id"] in ids]}
    return f"{context}\n\n<triage>\n{json.dumps(summary, ensure_ascii=False)}\n</triage>"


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
        if arm not in ("none", "kb", "full") or (arm != "none" and not meko):
            raise ValueError("A Meko arm needs a client")
        self.arm, self.run_id, self.store, self.meko, self.fix_prefix = arm, run_id, store, meko, fix_prefix
        self.datapack_id = meko.defaults.get("datapack_id") if meko else None
        if arm != "none" and not self.datapack_id:
            raise ValueError("Select an explicit datapack")
        self.meko_calls = self.meko_ms = 0
        self.timings = {}
        self.last_message_id = None  # the Meko turn the last decision logged; its decision trace shows what was used

    def _check_run(self):
        rows = self.store.query("SELECT datapack_id FROM runs WHERE run_id=?", (self.run_id,))
        if (not rows or rows[0]["datapack_id"] != self.datapack_id
                or (self.meko and self.meko.defaults.get("datapack_id") != self.datapack_id)):
            raise ValueError("This run belongs to another datapack")

    def _approved_hits(self, memory, ticket_id):
        """Require a recorded decision in this datapack and the exact memory returned by this search."""
        hits = [m for m in memory if is_fix(m)]
        counts = Counter(m["metadata"]["fix_id"] for m in hits)
        sources = {}
        for hit in hits:
            meta = hit["metadata"]
            fid = meta["fix_id"]
            if counts[fid] != 1 or meta.get("ticket_id") == ticket_id:
                continue
            mid = hit.get("id") or hit.get("memory_id")
            if not mid or meta.get("meko_datapack_id", self.datapack_id) != self.datapack_id:
                continue
            # Older Meko hits have no application run ID. Establish a unique origin using the
            # returned memory ID and datapack before checking the proposal and any supplied IDs.
            rows = self.store.query("""SELECT f.*, checks.inventory_kind, p.proposal_id FROM fixes f JOIN runs r USING(run_id)
                JOIN proposals p ON p.run_id=f.run_id AND p.ticket_id=f.source_ticket_id
                JOIN decisions d ON d.proposal_id=p.proposal_id AND d.decision=p.status
                LEFT JOIN proposal_checks checks ON checks.proposal_id=p.proposal_id
                WHERE r.datapack_id=? AND f.memory_id=? AND f.fix_id=? AND f.promoted=0
                  AND ((d.decision='approved' AND p.agent_id=f.learned_by)
                    OR (d.decision IN ('rejected','escalated') AND f.learned_by='human' AND d.fix_text IS NOT NULL))""",
                (self.datapack_id, mid, fid))
            if len(rows) != 1:
                continue
            source = rows[0]
            if any(meta[k] != source["run_id"] for k in ("run_id", "desk_run_id") if k in meta):
                continue
            if not any(k in meta for k in ("run_id", "desk_run_id", "meko_datapack_id")):
                continue
            legacy_pid = f"{source['run_id']}:{source['source_ticket_id']}"
            if source["proposal_id"] != meta.get("proposal_id", legacy_pid):
                continue
            if (source["source_ticket_id"] == meta.get("ticket_id") and source["family"] == meta.get("family")
                    and source["learned_by"] == hit.get("agent_id") and source["text"] == hit.get("memory")):
                sources[fid] = source
        return [m for m in hits if m["metadata"]["fix_id"] in sources], sources

    def _meko(self, tool, **args):
        self.meko_calls += 1
        start = time.perf_counter()
        try:
            return self.meko.call(tool, **args)
        finally:
            elapsed = int((time.perf_counter() - start) * 1000)
            self.meko_ms += elapsed
            self.timings[tool] = self.timings.get(tool, 0) + elapsed

    def _context(self, t, conv):
        """Return the triage context, raw search, approved hits and their local sources."""
        query = f"{t['subject']}\n{t['body']}"[:2000]
        if self.arm == "none":
            return "(The desk has no shared memory or documentation.)", {}, [], {}
        if self.arm == "kb":
            kb = self._meko("knowledgebase_search", query=query, conversation_id=conv, limit=4)["results"]
            return format_context(kb=kb), {}, [], {}
        # Meko extracts an observation from every logged ticket, and those outscore the curated fixes: in the live
        # test the reused fix came 10th of 10. A wide limit keeps the fixes in reach as tickets pile up. Triage
        # sees every fix returned, in short form; propose() then gives the other agents only the relevant ones.
        res = self._meko("context_search", query=query, conversation_id=conv, agent_id="triage", limit=25,
                         conversation_hit_distance=CONVERSATION_HIT_DISTANCE)
        r = res["results"]
        curated, sources = self._approved_hits(r["memory"], t["ticket_id"])
        return "", res, curated, sources

    def _followup(self, finding, ticket_id, conv, search):
        """One evidence-based retry only when a reviewed, compatible source could have been missed."""
        if not finding or finding["kind"] not in RULES:
            return None
        exists = self.store.query("""SELECT 1 FROM fixes f JOIN runs r USING(run_id)
            JOIN proposals p ON p.run_id=f.run_id AND p.ticket_id=f.source_ticket_id
            JOIN proposal_checks k USING(proposal_id) JOIN decisions d USING(proposal_id)
            WHERE r.datapack_id=? AND f.promoted=0 AND f.source_ticket_id<>? AND k.inventory_kind=?
              AND f.memory_id IS NOT NULL LIMIT 1""", (self.datapack_id, ticket_id, finding["kind"]))
        if not exists:
            return None
        query = f"{finding['dag']} {finding['sensor']} skipped inventory snapshot missing. {finding['reason']}"
        more = self._meko("memory_search", query=query, conversation_id=conv, agent_id="triage", limit=25)["results"]
        initial = search["results"]["memory"]
        seen = {m.get("id") or m.get("memory_id") for m in initial}
        additional = [m for m in more if is_fix(m) and (m.get("id") or m.get("memory_id")) not in seen]
        search["followup_ids"] = [m["metadata"]["fix_id"] for m in additional]
        search["results"]["memory"] = initial + additional
        return self._approved_hits(search["results"]["memory"], ticket_id)

    def propose(self, t):
        """Search before solving, triage, resolve. Stores the proposal as pending; returns the case for decide()."""
        self._check_run()
        usage, sim = Usage(), PipelineSim(t)
        self.last_message_id = None
        self.timings = {}
        self.meko_calls, self.meko_ms, agent, text = 0, 0, shift_agent(t), ticket_text(t)
        start = time.perf_counter()
        conv = uuid.uuid4().hex
        if self.arm == "full":
            conv = self._meko("conversation_create", agent_id=agent, title=f"{t['ticket_id']}: {t['subject']}",
                              metadata=json.dumps({"ticket_id": t["ticket_id"], "run_id": self.run_id}))["id"]
        context, search, curated, sources = self._context(t, conv)
        finding = inspect_inventory(t["subject"], t["body"], t["created_at"], sim) if self.arm == "full" else None
        curated, withheld = select_fixes(curated, sources, finding)
        if not curated and (retry := self._followup(finding, t["ticket_id"], conv, search)):
            curated, sources = retry
            curated, withheld = select_fixes(curated, sources, finding)
        r = search.get("results", {})
        curated.sort(key=lambda m: -m["score"])

        def brief_context(hits, compact=False):
            # A prior ticket conversation can repeat a fix which today's evidence ruled out.
            other = [] if finding else [m for m in r["memory"] if not is_fix(m)]
            history = [] if finding else r["conversation"]["hits"]
            return format_context(hits + other, r["knowledge_base"], history, compact=compact)

        if r:
            context = brief_context(curated, compact=True)
        evidence = f"\n<current_pipeline_checks>{json.dumps(finding)}</current_pipeline_checks>\n" if finding else ""
        if finding and curated:
            hit = curated[0]["metadata"]
            tri = {"family": hit["family"], "signature": finding["reason"], "severity": "unassessed",
                   "notes": "Verified with pipeline tools", "route": "reuse",
                   "known_fixes": [{"fix_id": hit["fix_id"], "applies": True, "why": finding["reason"]}]}
        else:
            tri = agents.triage(text, context + evidence, usage)
        # The other agents get, in full, only the fixes in triage's family or that triage says apply (at most 3, best
        # first), plus the best-scoring fix in case triage misread a vague ticket. In the final evaluation every
        # returned fix went to every request: about 10 of them, 13.4k tokens a request against 7.2k with runbooks only.
        applies = {k["fix_id"] for k in tri["known_fixes"] if k["applies"]}
        matched = [m for m in curated if m["metadata"].get("family") == tri["family"] or m["metadata"]["fix_id"] in applies][:3]
        shown = matched + [m for m in curated[:1] if m not in matched]
        if r:
            context = brief_context(shown) + evidence

        brief = resolver_brief(context, tri, shown)
        if finding:
            shown = curated[:1]
            route = "specialist"
            if shown:
                route = "verified repeat"
                prop = agents.adapt(agent, text, format_context(shown), finding, usage)
                if (prop["confidence"] != "high" or prop["reused_fix_id"].strip() != shown[0]["metadata"]["fix_id"]
                        or unsafe_wait(finding, prop["actions"])):
                    route = "resolver>specialist"
            if route.endswith("specialist"):
                # Give the specialist only the documents and fresh observations on a failed match.
                shown = []
                brief = resolver_brief(brief_context([]) + evidence, {**tri, "route": "investigate"}, [])
                prop = agents.resolve("specialist", text, brief, sim, usage, specialist=True)
        elif matched:
            # Known-fix lane: the resolver checks the matching fixes first, on a short budget, with only those fixes
            # and triage's read as context (the tools give it the rest). Triage can't verify from ticket text alone,
            # so a vague ticket mustn't hide a matching fix. If none applies, the specialist takes over with the
            # full context and the resolver's notes. A fix of another family no longer opens the lane: in the final
            # evaluation that sent 7 of 10 first-time tickets through 8 wasted resolver steps.
            known_brief = resolver_brief(format_context(matched), tri, matched)
            route, prop = "resolver", agents.resolve(agent, text, known_brief, sim, usage, max_steps=8)
            if not prop["reused_fix_id"].strip() and prop["confidence"] != "high":
                route = "resolver>specialist"
                prop = agents.resolve("specialist", text, f"{brief}\n\n<resolver_notes>\n{json.dumps(prop, indent=1)}\n</resolver_notes>",
                                      sim, usage, specialist=True)
            else:
                shown = matched
        elif tri["route"] == "investigate":
            route, prop = "specialist", agents.resolve("specialist", text, brief, sim, usage, specialist=True)
        else:
            route, prop = "resolver", agents.resolve(agent, text, brief, sim, usage)
        handler = "specialist" if route.endswith("specialist") else agent
        wall_ms, path_meko_ms = int((time.perf_counter() - start) * 1000), self.meko_ms  # write-back comes later, untimed

        returned = [m["metadata"]["fix_id"] for m in r.get("memory", []) if is_fix(m)]
        shown_ids = [m["metadata"]["fix_id"] for m in shown]
        cited = prop["reused_fix_id"].strip()
        reused = sources.get(cited) if cited in shown_ids else None
        block = ("Waiting longer cannot repair a different object path. Supply a correction."
                 if unsafe_wait(finding, prop["actions"]) else None)
        # Keep the attempted citation for audit. Only verified IDs can be used as fixes.
        prop = {**prop, "reused_fix_id": cited if reused else ""}
        pid = f"{self.run_id}:{t['ticket_id']}:{uuid.uuid4().hex}"
        case = {"ticket": t, "conv": conv, "agent": agent, "handler": handler, "route": route, "triage": tri, "proposal": prop,
                "reused": reused, "usage": usage, "steps": sim.steps, "wall_ms": wall_ms, "datapack_id": self.datapack_id,
                "meko_ms": path_meko_ms, "meko_calls": self.meko_calls, "search": search, "proposal_id": pid,
                "shown_ids": shown_ids, "cited_fix_id": cited, "invalid_citation": bool(cited and not reused),
                "finding": finding, "withheld": withheld, "timings": dict(self.timings), "review_block": block}
        with self.store.db:
            self.store.insert("proposals", {"proposal_id": pid, "run_id": self.run_id, "ticket_id": t["ticket_id"],
                                           "agent_id": handler, "triage": json.dumps(tri), "proposal": json.dumps(prop),
                                           "conversation_id": conv, "route": route, "root_cause": prop["root_cause"],
                                           "actions": json.dumps(prop["actions"]), "reused_fix_id": prop["reused_fix_id"] or None,
                                           "escalate_to": prop["escalate_to"] or None, "confidence": prop["confidence"],
                                           "status": "pending", "created_at": now()})
            self.store.insert("proposal_context", {"proposal_id": pid, "datapack_id": self.datapack_id,
                                                  "returned_ids": json.dumps(returned), "shown_ids": json.dumps(shown_ids),
                                                  "cited_fix_id": cited or None, "source_run_id": reused["run_id"] if reused else None,
                                                  "source_memory_id": reused["memory_id"] if reused else None})
            self.store.insert("proposal_checks", {"proposal_id": pid, "inventory_kind": finding and finding["kind"],
                                                  "finding": json.dumps(finding), "withheld": json.dumps(withheld),
                                                  "timings": json.dumps(case["timings"]), "review_block": block})
        return case

    def resume(self, proposal_id):
        """Deliver the immutable, already reviewed outcome without running the agents again."""
        self._check_run()
        fix_id, self.last_message_id = deliver(self.store, self.meko, self.run_id, proposal_id)
        return fix_id

    def decide(self, case, decision, human_fix=None, decided_by="on-call engineer", note="", *,
               human_family="other", human_signature=None, human_lesson=None, _eval_row=None):
        """Commit one review and its outbound work atomically. Repeating a submission only resumes delivery."""
        self._check_run()
        if decision not in ("approved", "rejected", "escalated"):
            raise ValueError("Unknown review decision")
        pid, t = case["proposal_id"], case["ticket"]
        human_fix = (human_fix or "").strip() if decision != "approved" else None
        if decision != "approved" and not human_fix:
            raise ValueError("A correction requires the reviewer's fix")
        if human_fix and human_family not in agents.FAMILIES:
            raise ValueError("Unknown incident family")
        with self.store.db as db:
            # Serialize competing reviewers before checking the proposal. No lock is held during delivery.
            db.execute("BEGIN IMMEDIATE")
            saved = db.execute("""SELECT p.*, c.datapack_id, c.cited_fix_id, c.source_run_id, c.source_memory_id,
                                         checks.finding, checks.withheld, checks.review_block
                                  FROM proposals p JOIN proposal_context c USING(proposal_id)
                                  JOIN proposal_checks checks USING(proposal_id)
                                  WHERE p.proposal_id=? AND p.run_id=?""", (pid, self.run_id)).fetchone()
            if (not saved or saved["datapack_id"] != self.datapack_id or case["datapack_id"] != self.datapack_id
                    or saved["ticket_id"] != t["ticket_id"] or saved["conversation_id"] != case["conv"]
                    or saved["agent_id"] != case["handler"] or json.loads(saved["proposal"]) != case["proposal"]
                    or json.loads(saved["triage"]) != case["triage"] or json.loads(saved["finding"]) != case["finding"]
                    or json.loads(saved["withheld"]) != case["withheld"]):
                raise ValueError("Proposal does not match the selected ticket, run or datapack")
            if decision == "approved" and saved["review_block"]:
                raise ValueError(saved["review_block"])
            if decision == "approved" and saved["cited_fix_id"] and not saved["reused_fix_id"]:
                raise ValueError("Cannot approve an unverified fix citation. Correct the proposal or run the agents again.")
            if saved["status"] != "pending":
                previous = db.execute("SELECT * FROM decisions WHERE proposal_id=?", (pid,)).fetchone()
                if not previous or previous["decision"] != decision or previous["fix_text"] != human_fix:
                    raise ValueError("This proposal already has a different decision")
            else:
                if db.execute("""SELECT 1 FROM proposals WHERE run_id=? AND ticket_id=? AND status<>'pending'""",
                              (self.run_id, t["ticket_id"])).fetchone():
                    raise ValueError("This ticket already has a decision in this run")
                db.execute("UPDATE proposals SET status=? WHERE proposal_id=?", (decision, pid))
                self.store.insert("decisions", {"proposal_id": pid, "decided_by": decided_by, "decision": decision,
                                                "fix_text": human_fix, "note": note, "decided_at": now()})
                if _eval_row is not None:
                    self.store.insert("ticket_results", _eval_row)
                if self.arm == "full":
                    reused_id = saved["reused_fix_id"] if decision == "approved" else None
                    if reused_id:
                        count = db.execute("""UPDATE fixes SET times_reused=times_reused+1
                                              WHERE run_id=? AND fix_id=? AND memory_id=? AND promoted=0
                                              AND run_id IN (SELECT run_id FROM runs WHERE datapack_id=?)""",
                                           (saved["source_run_id"], reused_id, saved["source_memory_id"], self.datapack_id))
                        if count.rowcount != 1:
                            raise ValueError("The source fix is no longer available in this datapack")
                    fix_id = reused_id or f"{self.fix_prefix}-{t['ticket_id'][2:]}"
                    payload = self._payload(case, decision, decided_by, fix_id, reused_id, human_fix,
                                            human_family, human_signature, human_lesson, _eval_row)
                    self.store.insert("writebacks", {"proposal_id": pid, "stage": "artifact" if reused_id else "memory",
                                                    "fix_id": fix_id, "payload": json.dumps(payload)})
        return self.resume(pid) if self.arm == "full" else None

    def handle(self, t, occurrence):
        """Evaluate once per ticket. Retries resume the saved review, including after a process restart."""
        self._check_run()
        recorded = self.store.query("SELECT * FROM ticket_results WHERE run_id=? AND ticket_id=?",
                                    (self.run_id, t["ticket_id"]))
        if recorded:
            if self.arm == "full":
                jobs = self.store.query("""SELECT w.proposal_id FROM writebacks w JOIN proposals p USING(proposal_id)
                                           WHERE p.run_id=? AND p.ticket_id=?""", (self.run_id, t["ticket_id"]))
                if jobs:
                    self.resume(jobs[0]["proposal_id"])
            return recorded[0]
        case, judge_usage = self.propose(t), Usage()
        prop, reused, usage, search = case["proposal"], case["reused"], case["usage"], case["search"]
        reused_id, handler, agent = prop["reused_fix_id"].strip(), case["handler"], case["agent"]
        params = dict(t["params"], ds_nodash=t["params"]["ds"].replace("-", ""))
        fix = _evaluation_fixes()[t["fix_key"]]
        reference = render({k: fix[k] for k in ("root_cause", "required_actions", "wrong_actions", "escalate_to")}, params)
        verdict = agents.judge(prop, reference, judge_usage)
        wrong_reuse = case["invalid_citation"] or (bool(reused) and reused["fix_key"] != t["fix_key"])
        correct = verdict["fix_correct"] and not wrong_reuse and not case["review_block"]
        # A correct proposal is approved and learned as the agent's, escalation or not. Otherwise a human
        # supplies the fix: after an escalation the agent asked for, or after rejecting the proposal.
        escalated = bool(prop["escalate_to"].strip())
        decision = "approved" if correct else "escalated" if escalated else "rejected"
        human_fix = render(fix["human_note"], params) if decision != "approved" else None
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
               "cross_agent": int(correct and bool(reused) and reused["learned_by"] != handler),
               "match_quality": search.get("match_quality"), "top_memory_score": top_memory,
               "fix_correct": int(correct), "wrong_reuse": int(wrong_reuse), "escalated": int(escalated),
               "decision": decision, "judge_note": verdict["note"]}
        self.decide(case, decision, human_fix, "judge (simulated reviewer)", verdict["note"],
                    human_family=fix["family"], human_lesson=fix["lesson"], _eval_row=row)
        return row

    def _payload(self, case, decision, decided_by, fix_id, reused_id, human_fix, human_family,
                 human_signature, human_lesson, eval_row):
        """Freeze the approved content before the first write. No reference lookup in live review."""
        t, prop, handler, usage = case["ticket"], case["proposal"], case["handler"], case["usage"]
        simulated = eval_row is not None
        source = "agent"
        if human_fix:
            source = "simulated_reviewer" if simulated else "human"
        meta = {"ticket_id": t["ticket_id"], "proposal_id": case["proposal_id"], "run_id": self.run_id,
                "desk_run_id": self.run_id,
                "fix_id": fix_id, "approved_by": decided_by, "reviewer_type": "simulated" if simulated else "human"}
        data = {}
        finding = case["finding"]
        kind = finding and finding["kind"]
        rule = ""
        if kind in RULES:
            rule = f" Condition: {RULES[kind]} {VERIFY}"
            meta["inventory_condition"] = kind
            if kind == "misfiled":
                excluded = [fid for fid, reason in case["withheld"].items() if reason == RULES["late"]]
                if excluded:
                    meta["exception_to"] = excluded
        if not reused_id:
            if human_fix:
                author, family = "human", human_family
                signature = (human_signature or "").strip() or t["subject"]
                lesson = (human_lesson or "").strip() or human_fix
                body = human_fix
            else:
                author, family = handler, prop["family"]
                signature, lesson = case["triage"]["signature"], prop["lesson"]
                body = f"Root cause: {prop['root_cause']} Fix: {' '.join(prop['actions'])}"
            text = f"Fix {fix_id} ({family}): {signature}. Lesson: {lesson}{rule} This case: {body}"
            data["memory"] = {"agent_id": author, "text": text,
                              "metadata": json.dumps({**meta, "family": family, "source": source})}
            data["fix"] = {"run_id": self.run_id, "fix_id": fix_id, "fix_key": eval_row["fix_key"] if simulated else None,
                           "family": family, "source_ticket_id": t["ticket_id"], "learned_by": author, "text": text}

        outcome = f"Reviewed correction by {decided_by}: {human_fix}" if human_fix else f"Approved proposal by {handler}"
        rca = (f"# RCA {t['ticket_id']}: {t['subject']}\n\n**Decision:** {decision}  \n**Fix id:** {fix_id}\n\n"
               f"{outcome}\n\n## Original proposal by {handler} ({decision})\n{prop['root_cause']}\n\n"
               + "\n".join(f"- {a}" for a in prop["actions"]) + "\n\n## Evidence\n" + "\n".join(f"- {e}" for e in prop["evidence"]))
        if finding:
            rca += f"\n\n## Inventory checks\n{rule}\n\n{json.dumps(finding, indent=2)}\n\nExcluded fixes: {json.dumps(case['withheld'])}"
        data["artifact"] = {"agent_id": handler, "filename": f"rca-{t['ticket_id']}.md", "content_type": "text/markdown",
                            "content_base64": base64.b64encode(rca.encode()).decode()}
        # Conversation recall should not recycle a rejected plan as a solution.
        resolution = human_fix or f"{prop['root_cause']} Actions: {' '.join(prop['actions'])}"
        data["message"] = {
            "agent_id": case["agent"], "input": ticket_text(t),
            "output": f"Proposal by {handler}: {decision}. {outcome}. Fix id: {fix_id}." + ("" if human_fix else f" {resolution}"),
            "plan": ["Search Meko before solving.", f"Diagnose with {handler}.", f"Record reviewed fix {fix_id}."],
            "reasoning": (human_fix or " ".join(prop["evidence"]) or prop["root_cause"])[:1500],
            "metadata": json.dumps({**meta, "cited_fix_id": case["cited_fix_id"] or None,
                                    "reused_fix_id": reused_id, "decision": decision})}
        data["usage"] = {"name": "LLM Response", "model": agents.MODEL,
                         "input_tokens": usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens,
                         "output_tokens": usage.output_tokens}
        return data
