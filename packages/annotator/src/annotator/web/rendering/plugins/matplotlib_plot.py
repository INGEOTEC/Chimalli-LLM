"""Plugin: la celda trae un JSON {"labels": [...], "values": [...]} y se
grafica con matplotlib (backend Agg, sin display). El PNG se escribe en
project.render_cache_dir con un nombre content-addressed (hash de valor +
options), asi que un re-render de una celda sin cambios es un cache hit y no
hace falta invalidacion explicita ni GC (el cache_dir es 100% regenerable)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..registry import register
from ..types import OutputMime, RenderContext, ResolvedContent


def _artifact_name(ctx: RenderContext) -> str:
    key = f"{ctx.value}|{json.dumps(ctx.options, sort_keys=True)}"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return f"{ctx.column}-{ctx.row_index}-{digest}.png"


def _generate(ctx: RenderContext, out_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    try:
        data = json.loads(ctx.value)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f"la celda debe traer un JSON {{labels, values}}: {exc}") from exc

    plot_labels = data.get("labels") or []
    values = data.get("values") or []
    chart = ctx.options.get("chart", "bar")

    ctx.cache_dir.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 4))
    if chart == "line":
        ax.plot(plot_labels, values)
    else:
        ax.bar(plot_labels, values)
    ax.set_title(ctx.options.get("title", ctx.column))
    fig.tight_layout()

    tmp_path = out_path.with_name(out_path.name + ".tmp")
    fig.savefig(tmp_path, format="png", dpi=110)
    plt.close(fig)
    tmp_path.replace(out_path)


@register("matplotlib_plot")
def matplotlib_plot(ctx: RenderContext) -> ResolvedContent:
    out_path = ctx.cache_dir / _artifact_name(ctx)
    if not out_path.exists():
        try:
            _generate(ctx, out_path)
        except Exception as exc:
            return ResolvedContent(mime=OutputMime.TEXT, value="", error=f"error generando plot: {exc}")
    return ResolvedContent(
        mime=OutputMime.PNG,
        asset_url=f"api/rows/{ctx.row_index}/render/{ctx.column}",
        source_path=out_path,
    )
