"""Deliver a recorded decision to Meko. No network calls inside SQLite transactions."""
import json

import httpx


class UnconfirmedWrite(RuntimeError):
    """A remote write may have succeeded. Do not send a second copy."""


def _recover_memory(meko, conv, memory, proposal_id):
    # memory_add has no idempotency key. Search only the originating conversation.
    meta = json.loads(memory["metadata"])
    hits = meko.call("memory_search", conversation_id=conv, run_id=conv, agent_id=memory["agent_id"],
                     query=memory["text"][:1800], limit=25)["results"]
    matches = [h.get("id") or h.get("memory_id") for h in hits if h.get("memory") == memory["text"]
               and h.get("agent_id") == memory["agent_id"] and (h.get("metadata") or {}).get("proposal_id") == proposal_id
               and h["metadata"].get("fix_id") == meta["fix_id"]]
    if len(matches) != 1 or not matches[0]:
        raise UnconfirmedWrite(f"Cannot confirm {meta['fix_id']} in Meko yet. Check the conversation and retry recovery. "
                               "The desk will not send another memory automatically.")
    return matches[0]


def deliver(store, meko, run_id, proposal_id):
    """Resume from the last durable checkpoint, returning the fix ID and trace message ID."""
    def advance(stage, next_stage, message_id=None):
        return store.db.execute("""UPDATE writebacks SET stage=?, message_id=COALESCE(?, message_id)
                                   WHERE proposal_id=? AND stage=?""",
                                (next_stage, message_id, proposal_id, stage)).rowcount

    while True:
        rows = store.query("""SELECT w.*, p.conversation_id FROM writebacks w
                              JOIN proposals p USING(proposal_id) JOIN proposal_context c USING(proposal_id)
                              JOIN runs r ON p.run_id=r.run_id AND r.datapack_id=c.datapack_id
                              WHERE w.proposal_id=? AND p.run_id=? AND c.datapack_id=?""",
                           (proposal_id, run_id, meko.defaults["datapack_id"]))
        if not rows:
            raise ValueError("No recorded decision for this run and datapack")
        job = rows[0]
        stage, conv = job["stage"], job["conversation_id"]
        if stage == "done":
            return job["fix_id"], job["message_id"]

        data = json.loads(job["payload"])
        # Claim non-idempotent writes before dispatch. A crash leaves a visible checkpoint.
        if stage in ("memory", "usage"):
            with store.db:
                if not advance(stage, "check_" + stage):
                    continue
        try:
            if stage in ("memory", "check_memory"):
                if stage == "memory":
                    added = meko.call("memory_add", conversation_id=conv, **data["memory"])
                    mid = added["results"][0]["id"]
                else:
                    mid = _recover_memory(meko, conv, data["memory"], proposal_id)
                if not mid:
                    raise UnconfirmedWrite("Meko did not return a memory ID")
                with store.db:
                    if advance("check_memory", "artifact"):
                        store.insert("fixes", {**data["fix"], "memory_id": mid})
            elif stage == "artifact":
                # Meko deduplicates identical artifact bytes and messages with the same seed.
                meko.call("artifact_put", conversation_id=conv, **data["artifact"])
                with store.db:
                    advance(stage, "message")
            elif stage == "message":
                msg = meko.call("conversation_add_message", conversation_id=conv, seed=proposal_id, **data["message"])
                with store.db:
                    advance(stage, "usage", msg["message_id"])
            elif stage == "usage":
                meko.call("track_token_usage", conversation_id=conv, message_id=job["message_id"], **data["usage"])
                with store.db:
                    advance("check_usage", "done")
            elif stage == "check_usage":
                raise UnconfirmedWrite(f"Check token tracking for message {job['message_id']} in Meko "
                                       f"before reconciling proposal {proposal_id}.")
            else:
                raise ValueError(f"Unknown write-back stage {stage}")
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            # No request was sent. A read timeout, by contrast, may follow a successful write.
            if stage in ("memory", "usage"):
                with store.db:
                    advance("check_" + stage, stage)
            raise


CONFIRMATIONS = {"memory-absent": ("check_memory", "memory"),
                 "usage-absent": ("check_usage", "usage"), "usage-recorded": ("check_usage", "done")}


def reconcile(store, proposal_id, confirmation):
    """Only after an operator has checked Meko. This changes local state without dispatching any writes."""
    expected, target = CONFIRMATIONS[confirmation]
    with store.db:
        changed = store.db.execute("UPDATE writebacks SET stage=? WHERE proposal_id=? AND stage=?",
                                   (target, proposal_id, expected)).rowcount
        if not changed:
            raise ValueError(f"No {expected} checkpoint for this proposal")


if __name__ == "__main__":
    import argparse

    from store import Store

    parser = argparse.ArgumentParser(description="Reconcile an uncertain operation only after checking Meko and stopping active retries.")
    parser.add_argument("--proposal", required=True)
    parser.add_argument("--confirmed", required=True, choices=CONFIRMATIONS)
    args = parser.parse_args()
    reconcile(Store(), args.proposal, args.confirmed)
    print("Updated local checkpoint. Resume the original run or refresh the approval page.")
