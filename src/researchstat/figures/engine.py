"""Figure engine entry point."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import scienceplots  # noqa: F401
from pydantic import BaseModel

from .models import FigureRequest
from .prototype import render_prototype_figure
from .renderers import render_figure_panel


class FigureSpec(BaseModel):
    style: Literal["prototype"] = "prototype"
    output_dir: str | Path


class UnsupportedFigureStyleError(ValueError):
    """Raised when a figure spec requests an unknown renderer."""


def render_analysis_figure(
    request: FigureRequest,
    output_dir: str | Path,
    *,
    export_png: bool = False,
    cjk_font: bool = False,
    title: str | None = None,
) -> dict[str, Path]:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    plt.style.use(["science", "no-latex"])
    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["font.size"] = 9
    if cjk_font:
        plt.rcParams["font.family"] = "sans-serif"
        plt.rcParams["font.sans-serif"] = [
            "Microsoft YaHei",
            "SimHei",
            "Noto Sans CJK SC",
            "DejaVu Sans",
        ]
        plt.rcParams["axes.unicode_minus"] = False
    else:
        plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["svg.hashsalt"] = "researchstat-v1"
    np.random.seed(42)

    fig, ax = plt.subplots(figsize=(request.width, request.height))
    render_figure_panel(
        ax=ax,
        kind=request.kind.value,
        data=request.data,
        x=request.x,
        y=request.y,
        group=request.group,
        time=request.time,
        survival=request.survival,
        analysis_result=request.analysis_result,
    )
    if title:
        title_pad = 12.0
        pairwise = (
            request.analysis_result.p_values.get("pairwise")
            if request.analysis_result is not None
            else None
        )
        if isinstance(pairwise, dict) and pairwise:
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            ax_box = ax.get_window_extent(renderer)
            tight_box = ax.get_tightbbox(renderer)
            extra_px = max(0.0, tight_box.y1 - ax_box.y1)
            extra_pt = extra_px * 72.0 / fig.dpi
            title_pad = max(14.0, extra_pt + 10.0)
        ax.set_title(title, pad=title_pad, fontsize=11, fontweight="bold")
    if cjk_font:
        tick_labels = [t.get_text() for t in ax.get_xticklabels()]
        if len(tick_labels) > 4 or any(len(lbl) > 8 for lbl in tick_labels):
            ax.tick_params(axis="x", labelrotation=15)
            for lbl in ax.get_xticklabels():
                lbl.set_ha("right")
    fig.tight_layout()

    base_name = f"{request.kind.value}_figure"
    svg_path = output / f"{base_name}.svg"
    pdf_path = output / f"{base_name}.pdf"
    tiff_path = output / f"{base_name}.tiff"
    save_kw = {"bbox_inches": "tight", "pad_inches": 0.15} if cjk_font else {}
    fig.savefig(
        svg_path,
        format="svg",
        metadata={"Date": "2026-01-01T00:00:00"},
        **save_kw,
    )
    fig.savefig(pdf_path, format="pdf", **save_kw)
    fig.savefig(tiff_path, format="tiff", dpi=request.dpi, **save_kw)
    png_path: Path | None = None
    if export_png:
        png_path = output / f"{base_name}.png"
        fig.savefig(png_path, format="png", dpi=request.dpi, **save_kw)
    plt.close(fig)

    spec = {
        "kind": request.kind.value,
        "analysis_id": request.analysis_id,
        "x": request.x,
        "y": request.y,
        "group": request.group,
        "time": request.time,
        "survival": request.survival,
        "analysis_result": (
            request.analysis_result.model_dump()
            if request.analysis_result is not None
            else None
        ),
        "renderer": "matplotlib+seaborn+statannotations",
        "svg_fonttype": "none",
        "tiff_dpi": request.dpi,
        "png_exported": export_png,
        "cjk_font": cjk_font,
    }
    spec_path = output / f"{base_name}_spec.json"
    spec_path.write_text(
        json.dumps(spec, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    result_paths: dict[str, Path] = {
        "svg": svg_path,
        "pdf": pdf_path,
        "tiff": tiff_path,
        "spec": spec_path,
    }
    if png_path is not None:
        result_paths["png"] = png_path
    return result_paths


def render_figure(
    request: FigureSpec | FigureRequest | dict,
    output_dir: str | Path | None = None,
) -> dict[str, Path]:
    if isinstance(request, FigureRequest):
        if output_dir is None:
            raise TypeError("FigureRequest rendering requires output_dir")
        return render_analysis_figure(request, output_dir)
    if isinstance(request, FigureSpec):
        return render_prototype_figure(request.output_dir)
    parsed = FigureSpec.model_validate(request)
    return render_prototype_figure(parsed.output_dir)
