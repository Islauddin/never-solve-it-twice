"""Shared display components for saved incidents and live reviews."""
from html import escape

import streamlit as st

from inventory import RULES, VERIFY


def header():
    st.html("""
    <style>
      .stMainBlockContainer {max-width:1200px;padding-top:4.3rem;padding-bottom:4rem}
      .mast {display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;
        padding:20px 26px;border-radius:16px;background:#102f39;color:#f7fffd}
      .mast strong {font-size:1.6rem;letter-spacing:-.7px}
      .mast small,.kicker {font:600 .75rem/1.5 monospace;text-transform:uppercase;letter-spacing:.09em}
      .mast small {color:#8ce2c6}
      .kicker {color:#0a705e}
      .summary {background:#eff8f5;border:1px solid #cce8e1;border-radius:14px;color:#123934;padding:18px 22px}
      .summary.amber {background:#fff7e6;border-color:#efdaac;color:#593d14}
      .summary strong {font-size:1.27rem;display:block;margin:4px 0}
      .summary code {color:inherit;background:transparent;font-size:.84rem;overflow-wrap:anywhere}
      .summary .paths {display:grid;grid-template-columns:max-content minmax(0,1fr);gap:4px 14px;margin-top:10px}
      .summary mark {background:#ffe0a0;color:inherit;border-radius:3px;font-weight:bold}
      @media(max-width:640px) {
        .mast {padding:14px 16px}
        .mast strong {font-size:1.35rem}
        .summary {padding:14px}
        .summary .paths {grid-template-columns:1fr}
      }
      .measure {margin:12px 0 20px}
      .measure div {display:flex;justify-content:space-between;gap:10px;align-items:center}
      .measure span {display:block;background:#dce8e7;border-radius:6px;margin-top:7px}
      .measure i {display:block;height:9px;border-radius:6px}
    </style>
    <div class="mast"><strong>Never Solve It Twice</strong><small>Data support &nbsp; / &nbsp; Meko</small></div>
    """)


def evidence_panel(finding, *, condition=False):
    if not finding:
        return
    kind = finding["kind"]
    if kind == "unknown":
        st.warning(f"Investigation required. {finding['reason']} No inventory fix qualified for reuse.")
        return
    f = {k: escape(str(v)) for k, v in finding.items()}
    title = "Late file" if kind == "late" else "Different folder"
    expected, actual = f["expected"], f["actual"]
    if kind == "misfiled":
        expected = expected.replace("dt=", "<mark>dt=</mark>")
        actual = actual.replace(f["ds"], f"<mark>{f['ds']}</mark>")
    st.html(f"""
      <section class="summary {'amber' if kind == 'misfiled' else ''}">
        <div class="kicker">Data date {f['ds']} &nbsp; / &nbsp; Sensor skipped &nbsp; / &nbsp; Raw partition absent</div>
        <strong>{title} · {f['arrived'][11:16]} arrival vs {f['cutoff'][11:16]} cutoff UTC</strong>
        {f['reason']}
        <div class="paths"><b>Expected</b><code>{expected}</code><b>Found</b><code>{actual}</code></div>
      </section>""")
    if condition:
        st.write(f"**Condition for reuse** · {RULES[kind]} {VERIFY}")
    with st.expander("Inspect the five pipeline checks"):
        st.caption("ERP job history · DAG configuration · DAG run · raw partition · landing bucket")
        st.json(finding)


def comparison(rows):
    st.dataframe(rows, hide_index=True, width="stretch")
