"""Reusable renderers for the professional figure engine."""

from __future__ import annotations

from typing import Any

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from statannotations.Annotator import Annotator

from ..engine.models import AnalysisResult


def _ordered_group_labels(
    data: pd.DataFrame,
    group: str,
    analysis_result: AnalysisResult | None,
) -> list[str]:
    sorted_vals = [str(value) for value in sorted(pd.unique(data[group]))]
    if analysis_result is None:
        return sorted_vals
    meta_groups = analysis_result.metadata.get("groups")
    if (
        isinstance(meta_groups, list)
        and len(meta_groups) == len(sorted_vals)
        and set(str(g) for g in meta_groups) == set(sorted_vals)
    ):
        return [str(g) for g in meta_groups]
    return sorted_vals


def _pairwise_annotations(
    ax: plt.Axes,
    data: pd.DataFrame,
    group: str,
    y: str,
    analysis_result: AnalysisResult | None,
) -> None:
    if analysis_result is None:
        return
    pairwise = analysis_result.p_values.get("pairwise")
    if not isinstance(pairwise, dict) or not pairwise:
        return

    labels = _ordered_group_labels(data, group, analysis_result)
    label_set = set(labels)
    pairs: list[tuple[str, str]] = []
    pvalues: list[float] = []
    for key, value in pairwise.items():
        if isinstance(value, dict) and "p_value" in value:
            p_raw = value["p_value"]
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            p_raw = value
        else:
            continue
        matched: tuple[str, str] | None = None
        for i in range(len(labels)):
            for j in range(i + 1, len(labels)):
                if f"{labels[i]}-{labels[j]}" == key or f"{labels[j]}-{labels[i]}" == key:
                    matched = (labels[i], labels[j])
                    break
            if matched is not None:
                break
        if matched is None and "-" in key:
            first, second = key.split("-", 1)
            if first in label_set and second in label_set:
                matched = (first, second)
        if matched is not None:
            pairs.append(matched)
            pvalues.append(float(p_raw))
    if not pairs:
        return

    annotator = Annotator(
        ax, pairs, data=data, x=group, y=y, order=labels
    )
    annotator.configure(
        test=None,
        text_format="star",
        loc="outside",
        verbose=False,
    )
    annotator.set_pvalues_and_annotate(pvalues)


def _extract_ci_pct(analysis_result: AnalysisResult | None) -> int:
    if analysis_result is None:
        return 95
    alpha = float(analysis_result.parameters.get("alpha", 0.05))
    ci_level = float(analysis_result.parameters.get("ci_level", 1.0 - alpha))
    return max(50, min(99, int(round(ci_level * 100))))


def render_scatter(
    ax: plt.Axes,
    data: pd.DataFrame,
    x: str,
    y: str,
    analysis_result: AnalysisResult | None = None,
) -> None:
    ci_pct = _extract_ci_pct(analysis_result)
    sns.regplot(
        data=data,
        x=x,
        y=y,
        ci=ci_pct,
        seed=42,
        scatter_kws={"s": 18, "alpha": 0.7},
        line_kws={"linewidth": 1.4},
        ax=ax,
    )
    ax.set_xlabel(x)
    ax.set_ylabel(y)


def render_boxplot(
    ax: plt.Axes,
    data: pd.DataFrame,
    group: str,
    y: str,
    analysis_result: AnalysisResult | None = None,
) -> None:
    labels = _ordered_group_labels(data, group, analysis_result)
    sns.boxplot(
        data=data,
        x=group,
        y=y,
        order=labels,
        width=0.5,
        ax=ax,
        color="white",
        linewidth=1.2,
    )
    sns.stripplot(
        data=data,
        x=group,
        y=y,
        order=labels,
        size=3.2,
        alpha=0.7,
        ax=ax,
    )
    _pairwise_annotations(ax, data, group, y, analysis_result)
    ax.set_xlabel(group)
    ax.set_ylabel(y)


def render_violin(
    ax: plt.Axes,
    data: pd.DataFrame,
    group: str,
    y: str,
    analysis_result: AnalysisResult | None = None,
) -> None:
    labels = _ordered_group_labels(data, group, analysis_result)
    sns.violinplot(
        data=data,
        x=group,
        y=y,
        order=labels,
        inner=None,
        cut=0,
        ax=ax,
        linewidth=1.0,
    )
    ci_pct = _extract_ci_pct(analysis_result)
    sns.pointplot(
        data=data,
        x=group,
        y=y,
        order=labels,
        errorbar=("ci", ci_pct),
        capsize=0.2,
        color="black",
        markersize=6,
        ax=ax,
    )
    _pairwise_annotations(ax, data, group, y, analysis_result)
    ax.set_xlabel(group)
    ax.set_ylabel(y)


def render_survival(
    ax: plt.Axes, data: pd.DataFrame, time: str, survival: str
) -> None:
    ax.step(
        data[time],
        data[survival],
        where="post",
        linewidth=1.6,
        color="#c44e52",
    )
    ax.set_ylim(0, 1.05)
    ax.set_xlabel(time)
    ax.set_ylabel("Survival probability")


def render_forest(
    ax: plt.Axes,
    analysis_result: AnalysisResult | None,
) -> None:
    if analysis_result is None:
        raise ValueError("Forest figure requires analysis_result")
    coefs = analysis_result.statistics.get("coefficients", {})
    rows: list[tuple[str, float, float, float, float]] = []
    for name, c in coefs.items():
        if name == "const":
            continue
        or_val = float(c.get("or", 1.0))
        lo = float(c.get("or_ci_lower", or_val))
        hi = float(c.get("or_ci_upper", or_val))
        p_val = float(c.get("p_value", 1.0))
        if or_val > 0 and lo > 0 and hi > 0:
            rows.append((str(name), or_val, lo, hi, p_val))
    if not rows:
        raise ValueError("No valid odds ratio terms available for forest plot")

    rows = list(reversed(rows))
    y_pos = list(range(len(rows)))
    ors = [r[1] for r in rows]
    lows = [max(min(o * 0.5, 1e-4), r[2]) for o, r in zip(ors, rows)]
    highs = [max(o, r[3]) for o, r in zip(ors, rows)]
    labels = [r[0] for r in rows]
    err_lo = [max(0.0, o - l) for o, l in zip(ors, lows)]
    err_hi = [max(0.0, h - o) for o, h in zip(ors, highs)]

    ci_pct = _extract_ci_pct(analysis_result)
    alpha = float(analysis_result.parameters.get("alpha", 0.05))
    colors = ["#C03221" if r[4] < alpha else "#16599C" for r in rows]

    ax.axvline(1.0, color="#64748B", linestyle="--", linewidth=1.0, zorder=1)
    for idx, (y_i, o_v, el, eh, col) in enumerate(zip(y_pos, ors, err_lo, err_hi, colors)):
        ax.errorbar(
            o_v,
            y_i,
            xerr=[[el], [eh]],
            fmt="s",
            color=col,
            ecolor=col,
            elinewidth=1.4,
            capsize=3.5,
            markersize=5.5,
            zorder=3,
        )

    ax.set_xscale("log")
    x_min = min(min(lows) * 0.75, 0.5)
    x_max = max(max(highs) * 1.45, 2.0)
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(-0.6, len(rows) - 0.3)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels)
    ax.set_xlabel(f"优势比 OR（{ci_pct}% CI，对数坐标）")
    ax.grid(axis="x", linestyle=":", alpha=0.45)

    for y_i, (_, o_v, l_v, h_v, p_v) in zip(y_pos, rows):
        p_txt = "<0.001" if p_v < 0.001 else f"{p_v:.3f}"
        ax.text(
            1.02,
            y_i,
            f"OR={o_v:.2f} ({l_v:.2f}–{h_v:.2f}), P={p_txt}" if not p_txt.startswith("<") else f"OR={o_v:.2f} ({l_v:.2f}–{h_v:.2f}), P<0.001",
            transform=ax.get_yaxis_transform(),
            va="center",
            ha="left",
            fontsize=8,
            color="#1E293B",
        )
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def render_bar(
    ax: plt.Axes,
    data: pd.DataFrame,
    group: str,
    y: str,
    analysis_result: AnalysisResult | None = None,
) -> None:
    ct = pd.crosstab(data[group].astype(str), data[y].astype(str))
    if analysis_result is not None:
        r_order = analysis_result.statistics.get("row_labels")
        c_order = analysis_result.statistics.get("col_labels")
        if isinstance(r_order, list) and set(r_order) == set(ct.index):
            ct = ct.reindex(index=r_order)
        if isinstance(c_order, list) and set(c_order) == set(ct.columns):
            ct = ct.reindex(columns=c_order)

    pct_df = ct.div(ct.sum(axis=1), axis=0) * 100.0
    palette = ["#16599C", "#5B9BD5", "#1B7A56", "#B45309", "#64748B", "#C03221"]
    x_pos = list(range(len(pct_df.index)))
    bottom = [0.0] * len(pct_df.index)

    for col_idx, col_name in enumerate(pct_df.columns):
        vals = pct_df[col_name].tolist()
        counts = ct[col_name].tolist()
        color = palette[col_idx % len(palette)]
        bars = ax.bar(
            x_pos,
            vals,
            bottom=bottom,
            width=0.58,
            label=str(col_name),
            color=color,
            edgecolor="white",
            linewidth=0.6,
        )
        for bar, pct_val, cnt_val, b_val in zip(bars, vals, counts, bottom):
            if pct_val >= 9.0:
                ax.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    b_val + pct_val / 2.0,
                    f"{pct_val:.1f}%\n(n={cnt_val})",
                    ha="center",
                    va="center",
                    fontsize=7.5,
                    color="white" if col_idx in {0, 2, 3, 5} else "#0F172A",
                    fontweight="bold",
                )
        bottom = [b + v for b, v in zip(bottom, vals)]

    ax.set_xticks(x_pos)
    ax.set_xticklabels([str(idx) for idx in pct_df.index])
    ax.set_ylim(0, 108)
    ax.set_xlabel(group)
    ax.set_ylabel("构成比 (%)")
    ax.legend(title=y, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=min(4, len(pct_df.columns)), frameon=False, fontsize=8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def render_figure_panel(
    ax: plt.Axes,
    kind: str,
    data: pd.DataFrame,
    x: str | None,
    y: str | None,
    group: str | None,
    time: str | None,
    survival: str | None,
    analysis_result: AnalysisResult | None,
) -> None:
    if kind == "scatter":
        if x is None or y is None:
            raise ValueError("Scatter figure requires x and y columns")
        render_scatter(ax, data, x, y, analysis_result=analysis_result)
    elif kind == "boxplot":
        if group is None or y is None:
            raise ValueError("Boxplot figure requires group and y columns")
        render_boxplot(ax, data, group, y, analysis_result)
    elif kind == "violin":
        if group is None or y is None:
            raise ValueError("Violin figure requires group and y columns")
        render_violin(ax, data, group, y, analysis_result)
    elif kind == "survival":
        if time is None or survival is None:
            raise ValueError("Survival figure requires time and survival columns")
        render_survival(ax, data, time, survival)
    elif kind == "forest":
        render_forest(ax, analysis_result)
    elif kind == "bar":
        if group is None or y is None:
            raise ValueError("Bar figure requires group and y columns")
        render_bar(ax, data, group, y, analysis_result)
    else:
        raise ValueError(f"Unsupported figure kind: {kind}")
