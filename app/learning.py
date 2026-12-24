"""Datapack-scoped Meko Self-learning. Only a deliberate click can start a verification."""
import uuid

import streamlit as st

from meko_client import Meko, MekoError


def request(datapack_id, operation, **params):
    if not datapack_id:
        raise ValueError("A selected datapack is required")
    client = Meko(agent_id="learning", datapack_id=datapack_id)
    result = client.call("selflearning_" + operation, conversation_id=uuid.uuid4().hex, **params)
    if not isinstance(result, dict) or result.get("datapack_id", datapack_id) != datapack_id:
        raise MekoError("No matching self-learning result")
    return result


def show_result(result):
    if result.get("nothing_added_since_last_run"):
        st.info("Meko skipped the replay because nothing has changed since the previous check.")
    elif result.get("indexing"):
        st.warning("Indexing is still in progress. Check again once the new material is searchable.")
    else:
        outcome = {"improved": "Improved", "no_change": "Unchanged", "worse": "Worse",
                   "no_baseline": "No baseline"}.get(result.get("outcome"), "Result returned")
        st.markdown(f"**Search quality · {outcome}**")
        cols = st.columns(2)
        for col, key in zip(cols, ("before", "after")):
            value = result.get(key, result.get(key + "_band"))
            if isinstance(value, dict):
                value = value.get("band", value.get("quality"))
            if value is not None:
                col.metric(key.title(), str(value))
    with st.expander("Meko verification response"):
        st.json(result)


def learning(datapack_id, *, allow_verify):
    st.subheader("Where did retrieval fall short?")
    st.caption("Search quality measures the strength of retrieved context. A separate review determines if the proposal is correct.")
    key = "quality-" + datapack_id
    if st.button("Load recent searches", type="primary"):
        status = request(datapack_id, "status", last="14d")
        log = request(datapack_id, "query_log", last="14d", band="low,mid")
        st.session_state[key] = status, log
    if key not in st.session_state:
        st.caption("Reads 14 days of Meko search activity. Owner or maintainer access is required.")
        return
    status, log = st.session_state[key]
    quality = status.get("quality", {})
    a, b, c = st.columns(3)
    a.metric("Searches", quality.get("searches", "—"))
    b.metric("High quality", f"{quality['pct']}%" if quality.get("searches") and "pct" in quality else "—")
    c.metric("Low or mid", log.get("total", "—"))
    todos = {t["id"]: t for t in status.get("todos", []) if t["id"] in status.get("open_fixes", [])}
    scope = st.selectbox("Search list", ["recent", *todos], key="scope-" + datapack_id,
                         format_func=lambda s: "Recent weak searches" if s == "recent" else todos[s]["title"])
    if scope != "recent":
        st.caption(todos[scope].get("why", ""))
        bucket = f"{key}-{scope}"
        if st.button("Load shortfalls"):
            st.session_state[bucket] = request(datapack_id, "shortfalls", last="14d", todo_id=scope)
        if bucket not in st.session_state:
            return
        log = st.session_state[bucket]
    entries = {r.get("log_id") or r.get("id"): r for r in log.get("searches", log.get("rows", []))}
    entries.pop(None, None)
    if not entries:
        st.info("No weak searches in this view yet. Run a ticket, then refresh after Meko indexes the search.")
        return
    if log.get("has_more"):
        st.caption(f"Showing the first {len(entries)} of {log['total']} searches.")
    selected = st.selectbox("Search", list(entries), key=f"search-{datapack_id}-{scope}",
                            format_func=lambda s: f"{entries[s]['band']} · {entries[s]['query'][:100]}")
    row = entries[selected]
    st.text(row["query"])
    st.caption(f"Reason · {row.get('reason')}   /   Score · {row.get('best_score')}   /   "
               f"{row.get('searched_at') or row.get('last_searched_at', '')}")
    if not allow_verify:
        st.info("Historical datapacks are read-only here. Choose a live demo datapack to replay a search.")
        return
    st.caption("After saving a reviewed fix, replay this query. Meko may save it as a test prompt and use one search credit.")
    saved = f"verified-{datapack_id}-{selected}"
    previous = st.session_state.get(saved, {})
    prompt_id = previous.get("test_prompt_id") or row.get("test_prompt_id")
    if st.button("Replay with Meko", key="verify-" + saved):
        args = {"test_prompt_id": prompt_id} if prompt_id else {"log_id": selected}
        st.session_state[saved] = request(datapack_id, "verify", **args)
    if saved in st.session_state:
        show_result(st.session_state[saved])
    elif row.get("latest_run"):
        show_result(row["latest_run"])
