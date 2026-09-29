"""notebook 01（流失定义、版本事故下钻、币价大跌周）的图。

解决什么问题：把"结论"画出来，让不看表的人 5 秒看懂。规范（dataviz）：
- 标题写结论（由 notebook 用数据生成后传进来），副标题写口径；
- 只有一个纵轴；要强调的那条线/那个格子用主色，其余用灰色（强调图）；
- 参考线（阈值、发布日）用虚线 + 名称；网格线是实线细灰；数字只标关键点。
"""
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import PercentFormatter

from src.analysis.charts_growth import CHANNEL_CN
from src.common.plot_style import (MUTED, SERIES_COLORS, TEXT_PRIMARY, TEXT_SECONDARY, add_reference_line,
                                   horizontal_grid, titles)

ACCENT = SERIES_COLORS[0]
DIM_CN = {"device_os": "系统", "app_version": "使用版本", "channel": "渠道", "signup_method": "注册方式",
          "country_tier": "地区"}


def plot_return_curve(curve, k_table, threshold, title, subtitle):
    """回流概率曲线 + 业务阈值 + 选定的 k；灰色小点标出不同范围下的"拐点"（它们在移动 → 没有真拐点）。"""
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.plot(curve["inactive_days_k"], curve["p_return_14d"], color=ACCENT)
    add_reference_line(ax, threshold, f"业务阈值 {threshold:.0%}")
    chosen = k_table[k_table["method"] == "threshold_rule"].iloc[0]
    ax.plot(chosen["k"], chosen["p_return_14d"], "o", ms=9, color=ACCENT, mec="white", mew=2, zorder=3)
    ax.annotate(f"k = {chosen['k']}：{chosen['p_return_14d']:.1%}", (chosen["k"], chosen["p_return_14d"]),
                xytext=(8, -18), textcoords="offset points", fontsize=10, color=TEXT_PRIMARY)
    for r in k_table[k_table["method"].str.startswith("knee")].itertuples():
        ax.plot(r.k, r.p_return_14d, "o", ms=7, color=MUTED, mec="white", mew=1.5, zorder=3)
        # 标签放在点的右上方、逐个错开，避免和选定的 k 的标签重叠
        ax.annotate(f"拐点(k≤{r.method.rsplit('_', 1)[-1]})", (r.k, r.p_return_14d), xytext=(8, 6),
                    textcoords="offset points", fontsize=8.5, color=TEXT_SECONDARY)
    ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.set_xlabel("已连续沉默的天数 k")
    ax.set_ylabel("之后 14 天内回来的比例")
    ax.set_ylim(0, None)
    titles(fig, title, subtitle)
    return fig


def plot_incident_daily(mons, inc, releases, title, subtitle, pad_before=28, pad_after=21):
    """两层小图（共用横轴）：注册完成率、D1 活跃/开始注册。事故格子用主色，其他三个格子灰色。"""
    start = inc["start"] - pd.Timedelta(days=pad_before)
    end = inc["end"] + pd.Timedelta(days=pad_after)
    target = f"{inc['device_os']} / {inc['signup_method']}"
    fig, axes = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
    for ax, (label, mon) in zip(axes, mons.items()):
        m = mon[(mon["signup_date"] >= start) & (mon["signup_date"] <= end)]
        for seg, g in m.groupby("segment"):
            is_target = seg == target
            ax.plot(g["signup_date"], g["rate"], color=ACCENT if is_target else MUTED,
                    lw=2 if is_target else 1.2, zorder=3 if is_target else 2,
                    label=target if is_target else None)
        ax.plot([], [], color=MUTED, lw=1.2, label="其他 3 个「系统 / 注册方式」组合")
        for r in releases.itertuples():
            ax.axvline(r.release_ts, color=TEXT_SECONDARY, lw=1.5, ls=(0, (6, 4)), zorder=1.5)
        ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        ax.set_ylabel(label)
    for r in releases.itertuples():
        axes[0].annotate(r.label, xy=(r.release_ts, 1), xycoords=("data", "axes fraction"), xytext=(3, -2),
                         textcoords="offset points", fontsize=8.5, color=TEXT_SECONDARY, va="top")
    axes[0].legend(loc="lower left", fontsize=9)
    axes[1].xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    axes[1].set_xlabel("开始注册日期（UTC）")
    titles(fig, title, subtitle)
    return fig


def plot_error_codes(err, title, subtitle):
    """事故分组：每 100 个开始注册的人对应的验证码失败次数，按错误码拆开，基线（灰）vs 事故窗口（主色）。"""
    e = err.sort_values("per_100_started_window")
    fig, ax = plt.subplots(figsize=(8, 3.6))
    y = range(len(e))
    ax.barh([i + 0.18 for i in y], e["per_100_started_baseline"], height=0.34, color=MUTED, label="基线（前后各 14 天）")
    bars = ax.barh([i - 0.18 for i in y], e["per_100_started_window"], height=0.34, color=ACCENT, label="事故窗口")
    for b in bars:
        ax.annotate(f"{b.get_width():.1f}", (b.get_width(), b.get_y() + b.get_height() / 2), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=9, color=TEXT_PRIMARY)
    ax.set_yticks(list(y), e["error_code"])
    ax.set_xlabel("每 100 个开始注册的人，失败的验证码尝试次数")
    horizontal_grid(ax)
    ax.legend(loc="lower right", fontsize=9)
    titles(fig, title, subtitle)
    return fig


def plot_breadth(seg_change, cells, shock_cells, title, subtitle):
    """左：大跌周各分组 DAU 变化（全部显著下跌 = 普跌）。
    右：同一指标、同四个格子（新用户 D1/开始注册，系统 × 注册方式）——大跌周 vs 版本事故，逐项可比。"""
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 5.2), gridspec_kw={"width_ratios": [1.25, 1]})
    s = seg_change.iloc[::-1].reset_index(drop=True)
    labels = [f"{DIM_CN.get(d, d)}：{CHANNEL_CN.get(v, v) if d == 'channel' else v}"
              for d, v in zip(s["dimension"], s["value"])]
    a1.hlines(range(len(s)), s["ci_low_pct"], s["ci_high_pct"], color=ACCENT, lw=2)
    a1.plot(s["change_pct"], range(len(s)), "o", ms=8, color=ACCENT, mec="white", mew=2)
    a1.set_yticks(range(len(s)), labels, fontsize=9)
    a1.axvline(0, color=TEXT_SECONDARY, lw=1.5, ls=(0, (6, 4)))
    a1.set_xlabel("DAU 变化（大跌周 vs 前 14 天日均，%）")
    a1.set_title(f"大跌周 DAU：{int((s['ci_high_pct'] < 0).sum())}/{len(s)} 个分组显著下跌", loc="left", fontsize=11)
    horizontal_grid(a1)
    # 右图：两件事各画一组点（上下错开一点），同一个格子放在同一行
    order = sorted(cells["value"])[::-1]
    for d, name, color, offset in [(shock_cells, "大跌周", SERIES_COLORS[1], 0.15),
                                   (cells, "版本事故", ACCENT, -0.15)]:
        d = d.set_index("value").loc[order].reset_index()
        y = [i + offset for i in range(len(d))]
        a2.hlines(y, d["ci_low_pp"], d["ci_high_pp"], color=color, lw=2)
        a2.plot(d["change_pp"], y, "o", ms=7, color=color, mec="white", mew=1.5,
                label=f"{name}（{int(d['significant_drop'].sum())}/{len(d)} 个格子显著下降）")
    a2.set_yticks(range(len(order)), order, fontsize=9)
    a2.axvline(0, color=TEXT_SECONDARY, lw=1.5, ls=(0, (6, 4)))
    a2.set_xlabel("新用户 D1 活跃/开始注册 变化（窗口 vs 前后 14 天，pp）")
    a2.set_title("同一指标、同四个格子", loc="left", fontsize=11)
    a2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=1, fontsize=9)
    horizontal_grid(a2)
    fig.tight_layout(rect=(0, 0, 1, 0.92))     # 顶部留出总标题和副标题的位置
    titles(fig, title, subtitle)
    return fig


def plot_market_vs_dau(indexed, win, title, subtitle):
    """DAU 和市场指数都换算成"基期 = 100"，同一个纵轴；灰色底色标出大跌周。线尾直接标名字，不用图例。"""
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ax.axvspan(win["start"], win["end"] + pd.Timedelta(days=1), color=MUTED, alpha=0.25, lw=0)
    ax.annotate("大跌周", xy=(win["start"], 1), xycoords=("data", "axes fraction"), xytext=(3, -3),
                textcoords="offset points", va="top", fontsize=9, color=TEXT_SECONDARY)
    for col, name, color in [("dau_100", "DAU", ACCENT), ("index_100", "市场指数（虚构）", SERIES_COLORS[1])]:
        ax.plot(indexed["d"], indexed[col], color=color)
        last = indexed.iloc[-1]
        ax.annotate(f"{name} {last[col]:.0f}", (last["d"], last[col]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=9.5, color=TEXT_PRIMARY)
    add_reference_line(ax, 100, "基期 = 100")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax.set_ylabel("指数（基期日均 = 100）")
    ax.margins(x=0.08)
    titles(fig, title, subtitle)
    return fig
