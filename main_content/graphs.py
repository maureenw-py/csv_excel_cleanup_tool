import matplotlib.pyplot as plt
from matplotlib import font_manager
import os, re
import pandas as pd
import matplotlib
import seaborn as sns
import numpy as np
matplotlib.use("Agg")



font_path = "fonts/DMSans-VariableFont_opsz,wght.ttf"
mono_font_path = "fonts/DMMono-Regular.ttf"

font_manager.fontManager.addfont(font_path)
font_manager.fontManager.addfont(mono_font_path)
FONT_FAMILY = ["DM Mono", "Fira Code", "monospace"]

C_BLUE_DARK  = "#4e90d6"  
C_BLUE_LIGHT = "#95beeb"  
C_TEXT       = "#2c2c2c" 
C_GRID       = "#dce8f5"   
C_SPINE      = "#b0c8e8"   
C_BOUND_LINE = "#7aabde"   

FILL_ALPHA   = 0.18     


def _apply_theme(fig, ax):
   
    for item in (
        [ax.title, ax.xaxis.label, ax.yaxis.label]
        + ax.get_xticklabels()
        + ax.get_yticklabels()
    ):
        item.set_fontfamily(FONT_FAMILY)

    plt.rcParams["font.family"] = FONT_FAMILY[0]

    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    for spine in ["left", "bottom"]:
        ax.spines[spine].set_color(C_SPINE)
        ax.spines[spine].set_linewidth(0.8)

    ax.yaxis.grid(True, color=C_GRID, linewidth=0.6, linestyle="-", zorder=0)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)

    ax.tick_params(
        axis="both",
        which="both",
        length=0,          
        labelsize=9,
        labelcolor=C_TEXT,
        pad=4,
    )

    ax.xaxis.label.set_color(C_TEXT)
    ax.yaxis.label.set_color(C_TEXT)
    ax.title.set_color(C_TEXT)

    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")


def _plot_box(series, col, ax, meta=None):
    
    box_col   = C_BLUE_DARK
    fill_col  = C_BLUE_LIGHT
    bound_col = C_BOUND_LINE

    numeric = pd.to_numeric(series, errors="coerce").dropna()

    sns.boxplot(
        x=numeric,
        ax=ax,
        boxprops      =dict(facecolor=fill_col, edgecolor=box_col,   linewidth=1.4, alpha=FILL_ALPHA + 0.1),
        medianprops   =dict(color=box_col,      linewidth=2.2),
        whiskerprops  =dict(color=box_col,      linewidth=1.1),
        capprops      =dict(color=box_col,      linewidth=1.4),
        flierprops    =dict(
            marker="o",
            markerfacecolor="none",
            markeredgecolor=box_col,
            markeredgewidth=0.9,
            markersize=4,
        ),
    )

    q1    = numeric.quantile(0.25)
    q3    = numeric.quantile(0.75)
    iqr   = q3 - q1
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr

    ax.axvline(
        lower,
        linestyle="--",
        linewidth=1.1,
        color=bound_col,
        alpha=0.75,
        label="Lower bound",
        zorder=2,
    )
    ax.axvline(
        upper,
        linestyle="--",
        linewidth=1.1,
        color=bound_col,
        alpha=0.75,
        label="Upper bound",
        zorder=2,
    )

    ax.set_xlabel(col, fontsize=10)

    legend = ax.legend(
        fontsize=8,
        frameon=True,
        framealpha=0.9,
        edgecolor=C_SPINE,
        facecolor="white",
        handlelength=1.6,
    )
    for text in legend.get_texts():
        text.set_color(C_TEXT)
        text.set_fontfamily(FONT_FAMILY)


def _render_plot(plot_type, series, col, ax, meta=None, freq=None):
    match plot_type:
        case "box":
            _plot_box(series, col, ax, meta)
        case _:
            raise ValueError(f"Unsupported plot_type: {plot_type}")
        

def save_plot(
    series,
    col,
    plot_type="line",
    freq=None,
    output_dir="plots",
    meta=None,
):
    os.makedirs(output_dir, exist_ok=True)

    suffix   = f"_{freq}" if freq else ""
    safe_col = re.sub(r"[^A-Za-z0-9_-]+", "_", str(col))
    filepath = os.path.join(output_dir, f"{safe_col}_{plot_type}{suffix}.svg")

    fig, ax = plt.subplots(figsize=(8, 4.5))

    _render_plot(plot_type, series, col, ax, meta)

    _apply_theme(fig, ax)

    if not ax.get_title():
        ax.set_title(f"{col} ({plot_type})", loc="left", fontsize=11, fontweight="normal")

    fig.tight_layout()
    fig.savefig(
        filepath,
        bbox_inches="tight",
        dpi=150,
        format="svg",
        facecolor="white", 
    )
    plt.close(fig)

    return filepath

