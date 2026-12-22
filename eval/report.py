"""Results table and charts for one evaluation: the none, kb and full runs over the same tickets.

    python eval/report.py                                  # the latest finished trio with the same tickets
    python eval/report.py --runs none-...,kb-...,full-...  # a specific trio

Writes eval/results/report-<full run id>/: results.csv, summary.md and three PNG charts.
"""
import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from store import Store  # noqa: E402

ARMS = ["full", "kb", "none"]
LABEL = {"full": "Meko memory (full)", "kb": "Runbooks only (kb)", "none": "No Meko (none)"}
# Default categorical slots 1-3 (validated for up to three series in every chart form), fixed per arm.
COLOR = {"full": "#257de0", "kb": "#f47230", "none": "#00b894"}
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
KINDS = ["first", "repeat", "near-miss"]


def pick_runs(store, given):
    if given:
        runs = given.split(",")
    else:
        latest = store.query("SELECT ticket_ids FROM runs WHERE arm = 'full' AND finished_at IS NOT NULL ORDER BY started_at DESC LIMIT 1")
        if not latest:
            sys.exit("no finished full run")
        runs = [store.query("SELECT run_id FROM runs WHERE arm = ? AND ticket_ids = ? AND finished_at IS NOT NULL "
                            "ORDER BY started_at DESC LIMIT 1", (arm, latest[0]["ticket_ids"]))[0]["run_id"] for arm in ARMS]
    return {store.query("SELECT arm FROM runs WHERE run_id = ?", (r,))[0]["arm"]: r for r in runs}


def load(store, runs):
    df = pd.DataFrame(store.query(f"SELECT * FROM ticket_results WHERE run_id IN ({','.join('?' * len(runs))})", tuple(runs.values())))
    df["kind"] = df.apply(lambda r: "near-miss" if r.near_miss else "first" if r.first_time else "repeat", axis=1)
    df["tokens"] = df.input_tokens + df.cache_read_tokens + df.cache_write_tokens + df.output_tokens
    df["seconds"] = df.wall_ms / 1000
    return df


def summary_table(df):
    g = df.groupby(["kind", "arm"])
    t = pd.DataFrame({
        "tickets": g.size(), "correct": g.fix_correct.sum(), "steps": g.tool_steps.mean(), "llm_calls": g.llm_calls.mean(),
        "tokens_k": g.tokens.mean() / 1000, "seconds": g.seconds.mean(),
        "llm_s": g.llm_ms.mean() / 1000, "meko_s": g.meko_ms.mean() / 1000,
        "cost_mUSD": g.cost_usd.mean() * 1000, "cost_per_correct_mUSD": g.cost_usd.sum() * 1000 / g.fix_correct.sum().where(lambda s: s > 0)})
    return t.reindex([(k, a) for k in KINDS for a in ARMS if (k, a) in t.index])


def change(new, old):
    return f"{(new - old) / old * 100:+.0f}%" if old else "n/a"


def bars(ax, groups, values, fmt):
    """Grouped bars: one group per x position, one bar per arm, 2px gaps, value labels on top."""
    width = 0.26
    for i, arm in enumerate(ARMS):
        xs = [x + (i - 1) * (width + 0.02) for x in range(len(groups))]
        vals = [values.get((g, arm)) for g in groups]
        b = ax.bar([x for x, v in zip(xs, vals) if v is not None], [v for v in vals if v is not None], width,
                   color=COLOR[arm], label=LABEL[arm], zorder=2)
        ax.bar_label(b, labels=[fmt(v) for v in vals if v is not None], padding=2, fontsize=8, color=TEXT)
    ax.set_xticks(range(len(groups)), [g.replace("first", "first-time") for g in groups], color=TEXT)
    style(ax)


def style(ax):
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=8, length=0)
    ax.margins(y=0.15)


def charts(df, t, out):
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": TEXT, "axes.titlecolor": TEXT, "axes.titlesize": 10})
    # 1. Effort per ticket, first-time against repeat: one panel per measure (one axis each, never two).
    metrics = [("steps", "Tool steps", "{:.1f}"), ("tokens_k", "Tokens (thousands)", "{:.0f}k"),
               ("seconds", "Wall time (s)", "{:.0f}"), ("cost_per_correct_mUSD", "Cost per correct fix (m$)", "{:.1f}")]
    fig, axes = plt.subplots(1, 4, figsize=(13, 4), layout="constrained")
    for ax, (col, title, fmt) in zip(axes, metrics):
        bars(ax, ["first", "repeat"], t[col].dropna().to_dict(), fmt.format)
        ax.set_title(title, loc="left")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside lower left", ncol=3, frameon=False, fontsize=9)
    fig.suptitle("Effort per ticket: first-time against repeat", x=0.01, ha="left", fontsize=12, color=TEXT)
    fig.savefig(out / "effort_first_vs_repeat.png", dpi=160, facecolor="white")

    # 2. Share of correct fixes by ticket kind.
    fig, ax = plt.subplots(figsize=(7, 4), layout="constrained")
    rate = (t.correct / t.tickets * 100).to_dict()
    bars(ax, [k for k in KINDS if (k, "full") in t.index], rate, lambda v: f"{v:.0f}%")
    ax.set_ylim(0, 115)
    ax.set_title("Correct fixes (% of tickets)", loc="left")
    fig.legend(*ax.get_legend_handles_labels(), loc="outside lower left", ncol=3, frameon=False, fontsize=9)
    fig.savefig(out / "correct_by_kind.png", dpi=160, facecolor="white")

    # 3. Tool steps ticket by ticket; dots mark the repeats, where memory should cut the work.
    fig, ax = plt.subplots(figsize=(11, 4), layout="constrained")
    order = {tid: i for i, tid in enumerate(sorted(df.ticket_id.unique()))}
    for arm in ARMS:
        d = df[df.arm == arm].assign(x=lambda d: d.ticket_id.map(order)).sort_values("x")
        ax.plot(d.x, d.tool_steps, color=COLOR[arm], linewidth=2, label=LABEL[arm], zorder=3)
        rep = d[d.kind == "repeat"]
        ax.scatter(rep.x, rep.tool_steps, s=64, color=COLOR[arm], edgecolor="white", linewidth=2, zorder=4)
    ax.set_xticks(range(len(order)), list(order), rotation=90 if len(order) > 15 else 0, fontsize=7)
    ax.set_title("Tool steps per ticket, in ticket order (dots: repeat tickets)", loc="left")
    style(ax)
    ax.set_ylim(bottom=0)
    fig.legend(*ax.get_legend_handles_labels(), loc="outside lower left", ncol=3, frameon=False, fontsize=9)
    fig.savefig(out / "steps_by_ticket.png", dpi=160, facecolor="white")
    plt.close("all")


def markdown(df, t, runs):
    f = lambda kind, arm, col: t.loc[(kind, arm), col] if (kind, arm) in t.index else None  # noqa: E731
    lines = [f"# Results: {runs['full']}", "", "Runs: " + ", ".join(f"`{runs[a]}`" for a in ARMS if a in runs),
             f"Tickets: {df.ticket_id.nunique()} ({', '.join(f'{k} {int((df[df.arm == 'full'].kind == k).sum())}' for k in KINDS)})", ""]
    if f("repeat", "full", "steps") is not None and f("repeat", "kb", "steps") is not None:
        lines += ["## Headline: repeat tickets", "",
                  "| | Meko memory against runbooks only | Meko memory against no Meko |", "|---|---|---|"]
        for col, name in [("correct", "Correct fixes"), ("steps", "Tool steps"), ("llm_calls", "LLM calls"), ("tokens_k", "Tokens"),
                          ("seconds", "Wall time"), ("cost_mUSD", "Cost per ticket"), ("cost_per_correct_mUSD", "Cost per correct fix")]:
            if col == "correct":
                cells = [f"{int(f('repeat', 'full', col))}/{int(f('repeat', 'full', 'tickets'))} against "
                         f"{int(f('repeat', a, col))}/{int(f('repeat', a, 'tickets'))}" for a in ("kb", "none")]
            else:
                cells = [change(f("repeat", "full", col), f("repeat", a, col)) for a in ("kb", "none")]
            lines.append(f"| {name} | {cells[0]} | {cells[1]} |")
        lines += ["", f"Within the Meko arm, repeats against first-time: tool steps {change(f('repeat', 'full', 'steps'), f('first', 'full', 'steps'))}, "
                  f"tokens {change(f('repeat', 'full', 'tokens_k'), f('first', 'full', 'tokens_k'))}.", ""]
    lines += ["## By ticket kind and arm", "", t.round(1).reset_index().to_markdown(index=False), ""]
    reuse = df[(df.arm == "full") & df.reused_fix_id.notna()][["ticket_id", "family", "kind", "agent_id", "reused_fix_id",
                                                                "reused_from_agent", "cross_agent", "fix_correct", "wrong_reuse"]]
    lines += [f"## Reused fixes in the Meko arm ({int(reuse.cross_agent.sum())} learned by another agent)", "",
              reuse.to_markdown(index=False) if len(reuse) else "None.", "",
              "![Effort per ticket](effort_first_vs_repeat.png)", "", "![Correct fixes](correct_by_kind.png)", "",
              "![Tool steps per ticket](steps_by_ticket.png)", ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", help="comma-separated run ids (one per arm); default: the latest finished trio")
    args = ap.parse_args()
    store = Store()
    runs = pick_runs(store, args.runs)
    df = load(store, runs)
    t = summary_table(df)
    out = ROOT / "eval/results" / f"report-{runs['full']}"
    out.mkdir(parents=True, exist_ok=True)
    df.drop(columns=["judge_note"]).to_csv(out / "results.csv", index=False)
    charts(df, t, out)
    (out / "summary.md").write_text(markdown(df, t, runs), encoding="utf-8")
    print(t.round(1).to_string())
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
