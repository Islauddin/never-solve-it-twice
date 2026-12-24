"""Run with python -m streamlit run app/dashboard.py."""
import os
import sqlite3
import sys
import uuid
from contextlib import closing
from pathlib import Path

import httpx
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.components import header  # noqa: E402
from app.replay import FULL, RESULTS, benchmark, replay  # noqa: E402


def connected(page):
    from agents import MODEL
    from app.approve import meko_datapacks, review
    from app.learning import learning
    from eval.run import create_datapack, upload_knowledge
    from meko_client import Meko
    from orchestrator import now
    from store import Store

    if not os.environ.get("MEKO_API_KEY"):
        st.info("Add MEKO_API_KEY to .env for this view. Ticket replay and Benchmark work offline.")
        return
    store = Store(ROOT / ".desk/live.db")
    demos = store.query("SELECT * FROM runs WHERE run_id LIKE 'demo-%' ORDER BY started_at DESC")
    names = meko_datapacks()
    live = {r["datapack_id"]: names[r["datapack_id"]] for r in demos if r["finished_at"] and r["datapack_id"] in names}
    if page == "Self-learning":
        options = live.copy()
        path = RESULTS / "store.db"
        if path.exists():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                row = db.execute("SELECT datapack_id FROM runs WHERE run_id=?", (FULL,)).fetchone()
                if row and row[0] in names:
                    options[row[0]] = names[row[0]] + " · historical"
        if not options:
            st.info("Create a demo datapack in Live desk to start collecting searches.")
            return
        dp = st.selectbox("Datapack", list(options), format_func=options.get, key="learning_dp")
        learning(dp, allow_verify=dp in live)
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        st.info("Add ANTHROPIC_API_KEY to .env to run the support agents.")
        return

    def prepare(client, dp, run_id):
        upload_knowledge(client, dp)
        store.execute("UPDATE runs SET finished_at=? WHERE run_id=? AND datapack_id=?", (now(), run_id, dp))
        meko_datapacks.clear()
        st.session_state.selected_datapack = dp
        st.rerun()

    with st.expander("Prepare a separate live demo", expanded=not live):
        st.write("Create a fresh Meko datapack with the nine project documents and no previous tickets or fixes. "
                 "Uploads use your account quota and indexing can take several minutes. Live records stay in .desk/live.db.")
        st.caption(f"{len(names)} datapacks visible. A new demo requires a free slot in your plan.")
        for run in demos:
            dp = run["datapack_id"]
            if not run["finished_at"] and dp in names:
                st.warning(f"Setup incomplete for {names[dp]}. Resume the upload in the same datapack.")
                if st.button("Resume setup", key="setup-" + dp):
                    with st.spinner("Checking project documents…"):
                        prepare(Meko(agent_id="demo", datapack_id=dp), dp, run["run_id"])
        if st.button("Create demo datapack and upload documents"):
            with st.spinner("Preparing the demo datapack…"):
                client = Meko(agent_id="demo", datapack_id=None)
                dp = create_datapack(client, demo=True)
                run_id = "demo-" + uuid.uuid4().hex
                store.upsert("runs", {"run_id": run_id, "arm": "full", "datapack_id": dp,
                                      "model": MODEL, "started_at": now()})
                meko_datapacks.clear()
                prepare(client, dp, run_id)
    if live:
        review(store, live, guided=True)


st.set_page_config(page_title="Never Solve It Twice", page_icon=":material/hub:", layout="wide")
header()
page = st.segmented_control("Workspace", ["Ticket replay", "Benchmark", "Live desk", "Self-learning"],
                            default="Ticket replay", label_visibility="collapsed", width="stretch", required=True)
if page in {"Ticket replay", "Benchmark"}:
    st.caption(("RECORDED DECEMBER 21 RUN" if page == "Ticket replay" else "SAVED EVIDENCE")
               + "    ·    Synthetic incidents    ·    Simulated reviews    ·    Offline")
    if page == "Ticket replay":
        replay()
    else:
        benchmark()
else:
    try:
        connected(page)
    except (httpx.HTTPError, RuntimeError, KeyError) as error:
        st.error(f"Unable to complete the Meko request ({type(error).__name__}). Check connectivity, permissions and quota. "
                 "If setup was interrupted, check your datapacks before creating another.")
