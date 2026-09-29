"""统一的图表样式：中文字体回退 + 配色 + 克制的坐标轴。

解决什么问题：同一份代码在 Windows（微软雅黑）、macOS（苹方）、Linux（文泉驿/Noto）上画图都不出现
中文方框乱码；所有图用同一套固定顺序的配色，读者不用每张图重新学习颜色。
用法：在画图脚本开头调用 apply_style()；画完用 save_figure() 存到 outputs/figures/。
"""
import warnings

import matplotlib
import matplotlib.pyplot as plt
from matplotlib import font_manager

from config import FIGURES_DIR

# 回退顺序：Windows → Windows → macOS → Linux → Linux（谁先找到用谁）
CJK_FONT_FALLBACK = [
    "Microsoft YaHei", "SimHei", "PingFang SC", "WenQuanYi Zen Hei", "Noto Sans CJK SC",
]

# 分类配色：固定顺序使用、不循环（顺序本身经过色盲可分性校验，见 dataviz 规范）
SERIES_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2",
                 "#ec4647"]
# 状态色只用于"好/警告/严重"，不要拿来当第 N 个系列
STATUS_COLORS = {"good": "#0aac23", "warning": "#fbb315", "serious": "#f18a59",
                 "critical": "#dc3c3d"}
TEXT_PRIMARY, TEXT_SECONDARY, GRID_COLOR = "#191919", "#666666", "#e5e5e5"
MUTED = "#c2c2c2"           # "其余"对照组的灰色：强调图里只有主角用颜色，其他都用它


def find_cjk_font():
    """按回退顺序返回本机第一个可用的中文字体名；一个都没有时发出警告并返回 None。"""
    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in CJK_FONT_FALLBACK:
        if name in installed:
            return name
    warnings.warn(
        "没有找到可用的中文字体（" + " / ".join(CJK_FONT_FALLBACK) + "），图中的中文可能显示为方框。"
        "Windows 一般自带微软雅黑；Linux 可安装 fonts-wqy-zenhei 或 Noto Sans CJK。",
        stacklevel=2,
    )
    return None


def apply_style():
    """设置全局 matplotlib 样式；返回实际使用的中文字体名（可能是 None）。"""
    font = find_cjk_font()
    matplotlib.rcParams.update({
        # 把整个回退列表交给 matplotlib，缺字时会按顺序找下一个字体
        "font.family": "sans-serif",
        "font.sans-serif": CJK_FONT_FALLBACK + ["DejaVu Sans"],
        "axes.unicode_minus": False,          # 用普通连字符显示负号，避免中文字体缺"−"字形
        "axes.axisbelow": True,               # 网格线画在柱子和点的下面
        "text.parse_math": False,             # 图里会出现多个 "$" 金额，不能被当成数学公式解析
        "axes.prop_cycle": matplotlib.cycler(color=SERIES_COLORS),
        "axes.edgecolor": GRID_COLOR, "axes.labelcolor": TEXT_SECONDARY,
        "axes.titlecolor": TEXT_PRIMARY, "axes.titleweight": "bold",
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID_COLOR, "grid.linewidth": 0.8,
        "xtick.color": TEXT_SECONDARY, "ytick.color": TEXT_SECONDARY,
        "lines.linewidth": 2.0, "lines.markersize": 6,
        "figure.dpi": 110, "savefig.dpi": 150, "savefig.bbox": "tight",
        "legend.frameon": False,
    })
    return font


def save_figure(fig, filename, figures_dir=FIGURES_DIR):
    """把图存到 outputs/figures/（自动建目录）并关闭，返回路径。

    metadata 里去掉 matplotlib 版本号：换一台机器重跑，只要图没变，PNG 文件就逐字节一样。
    """
    figures_dir.mkdir(parents=True, exist_ok=True)
    path = figures_dir / filename
    fig.savefig(path, facecolor="white", metadata={"Software": None})
    plt.close(fig)
    return path


def add_reference_line(ax, value, label, axis="y"):
    """参考线（阈值/目标/基准）：1.5px 虚线、次要文字色（不用系列色），末端写上名称和数值。"""
    style = {"color": TEXT_SECONDARY, "lw": 1.5, "ls": (0, (6, 4)), "zorder": 1.5}
    if axis == "y":
        ax.axhline(value, **style)
        ax.annotate(label, xy=(1, value), xycoords=("axes fraction", "data"), xytext=(0, 3),
                    textcoords="offset points", ha="right", va="bottom", fontsize=9, color=TEXT_SECONDARY)
    else:
        # 竖线常和横向柱子交叉：画在柱子上面，名称写在坐标区上沿之外，避免压住柱子
        ax.axvline(value, **{**style, "zorder": 3})
        ax.annotate(label, xy=(value, 1), xycoords=("data", "axes fraction"), xytext=(0, 2),
                    textcoords="offset points", ha="center", va="bottom", fontsize=9, color=TEXT_SECONDARY)


def titles(fig, title, subtitle=None):
    """图的标题写"结论"（不是指标名），副标题写口径/数据范围；都左对齐，副标题用次要文字色。"""
    fig.suptitle(title, x=0.01, y=1.0, ha="left", va="bottom", fontsize=13, fontweight="bold",
                 color=TEXT_PRIMARY)
    if subtitle:
        fig.text(0.01, 0.985, subtitle, ha="left", va="top", fontsize=9.5, color=TEXT_SECONDARY)


def label_bars(ax, bars, fmt, horizontal=True):
    """在柱子末端写一个数（只写一个数，见 dataviz 规范），文字用正文色而不是柱子的颜色。"""
    for b in bars:
        v = b.get_width() if horizontal else b.get_height()
        if horizontal:
            ax.annotate(fmt(v), xy=(v, b.get_y() + b.get_height() / 2), xytext=(4 if v >= 0 else -4, 0),
                        textcoords="offset points", ha="left" if v >= 0 else "right", va="center",
                        fontsize=9, color=TEXT_PRIMARY)
        else:
            ax.annotate(fmt(v), xy=(b.get_x() + b.get_width() / 2, v), xytext=(0, 3), textcoords="offset points",
                        ha="center", va="bottom", fontsize=9, color=TEXT_PRIMARY)


def horizontal_grid(ax):
    """横向条形图：网格线改成竖的（跟着数值轴走），类别轴不画网格。"""
    ax.grid(axis="x", color=GRID_COLOR, linewidth=0.8)
    ax.grid(axis="y", visible=False)
