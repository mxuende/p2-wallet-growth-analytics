"""notebook 02–05（渠道、激活、流失模型、召回实验）的图。

解决什么问题：增长决策（预算挪到哪、新手引导推什么、名单取多长、券发给谁）要让业务方一眼看懂。
规范同 charts_retention.py：标题写结论（notebook 用数据生成），只有一个纵轴，参考线虚线带名称，
单系列不画图例、用主色；需要强调的条用主色、其余灰色；柱子末端只标一个数。
"""
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

from src.common.plot_style import (MUTED, SERIES_COLORS, TEXT_PRIMARY, TEXT_SECONDARY, add_reference_line,
                                   horizontal_grid, label_bars, titles)

ACCENT = SERIES_COLORS[0]
CHANNEL_CN = {"airdrop_campaign": "空投活动", "app_store_search": "应用商店搜索", "paid_social": "社媒投放",
              "kol": "KOL 博主", "referral": "邀请", "organic": "自然流量"}
TIER_CN = {"high": "高价值层", "mid": "中价值层", "low": "低价值层", "all": "全体"}


def plot_channel(ltv, title, subtitle):
    """三张小图同一渠道顺序：CAC（买一个用户多少钱）→ LTV90/CAC（回本线 = 1）→ D30 留存，横向对照"便宜 ≠ 好"。"""
    d = ltv.dropna(subset=["ltv_to_cac"]).sort_values("ltv_to_cac")
    names = [CHANNEL_CN[c] for c in d["channel"]]
    fig, (a0, a1, a2) = plt.subplots(1, 3, figsize=(12, 3.8), sharey=True)
    label_bars(a0, a0.barh(names, d["cac_per_registered_usd"], height=0.45, color=MUTED), lambda v: f"${v:.2f}")
    a0.set_xlabel("每个注册用户的 CAC（USD）")
    label_bars(a1, a1.barh(names, d["ltv_to_cac"], height=0.45, color=ACCENT), lambda v: f"{v:.2f}")
    add_reference_line(a1, 1.0, "回本线 1.0", axis="x")
    a1.set_xlabel("90 天人均净手续费 ÷ CAC")
    label_bars(a2, a2.barh(names, d["d30_retention"], height=0.45, color=MUTED), lambda v: f"{v:.1%}")
    a2.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    a2.set_xlabel("D30 留存")
    for a in (a0, a1, a2):
        horizontal_grid(a)
        a.margins(x=0.18)
    fig.tight_layout(rect=(0, 0, 1, 0.9))      # 顶部留出总标题和副标题的位置
    titles(fig, title, subtitle)
    return fig


def plot_aha_combos(combos, title, subtitle):
    """8 种"72 小时内做了哪几件事"的组合各自的 D30；三件都做的组合用主色，其余灰色。"""
    c = combos.sort_values("retention")
    colors = [ACCENT if n == 3 else MUTED for n in c["n_actions"]]
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    label_bars(ax, ax.barh(c["combo"], c["retention"], height=0.5, color=colors), lambda v: f"{v:.1%}")
    ax.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.set_xlabel("D30 留存（完成注册后第 30 天打开 App 的比例）")
    horizontal_grid(ax)
    ax.margins(x=0.12)
    titles(fig, title, subtitle)
    return fig


def plot_aha_estimates(est, title, subtitle):
    """同一个问题、三种估法：aha 组的 D30 比"假如他们没做完"高多少 pp。控制得越多，差距越小。"""
    e = est.iloc[::-1]
    fig, ax = plt.subplots(figsize=(8.5, 3.0))
    label_bars(ax, ax.barh(e["description"], e["att_pp"], height=0.45, color=ACCENT), lambda v: f"{v:.1f} pp")
    ax.set_xlabel("aha 组 D30 的提升（pp，逻辑回归 + g-computation）")
    horizontal_grid(ax)
    ax.margins(x=0.12)
    titles(fig, title, subtitle)
    return fig


def plot_churn_eval(calib, lift, title, subtitle):
    """左：校准曲线（点越贴近虚线越准）；右：十分位提升（第 1 档 = 风险最高的 10%）。"""
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10.5, 4.2))
    a1.plot([0, 1], [0, 1], color=TEXT_SECONDARY, lw=1.5, ls=(0, (6, 4)))
    a1.annotate("完美校准", (0.62, 0.66), rotation=38, fontsize=9, color=TEXT_SECONDARY)
    a1.plot(calib["mean_pred"], calib["observed_rate"], "-o", color=ACCENT, ms=7, mec="white", mew=2)
    for a in (a1.xaxis, a1.yaxis):
        a.set_major_formatter(PercentFormatter(1.0, decimals=0))
    a1.set_xlabel("平均预测流失概率（每组 10% 的人）")
    a1.set_ylabel("实际流失率")
    a1.set_title("校准曲线", loc="left", fontsize=11)
    bars = a2.bar(lift["decile"], lift["lift"], width=0.5, color=ACCENT)
    label_bars(a2, bars[:1], lambda v: f"{v:.2f}×", horizontal=False)
    add_reference_line(a2, 1.0, "平均水平 1.0×")
    a2.set_xticks(lift["decile"])
    a2.set_xlabel("风险十分位（1 = 最高）")
    a2.set_ylabel("流失率 ÷ 总体流失率")
    a2.set_title("十分位提升", loc="left", fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.92))     # 顶部留出总标题和副标题的位置
    titles(fig, title, subtitle)
    return fig


def plot_importance(imp, title, subtitle, top=10):
    """测试集置换重要性：打乱一个特征后 AUC 下降多少（细线 = 5 次打乱的标准差）。"""
    d = imp.nsmallest(top, "rank").iloc[::-1]
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    ax.barh(d["feature_cn"], d["auc_drop_mean"], height=0.45, color=ACCENT, xerr=d["auc_drop_std"],
            error_kw={"ecolor": TEXT_SECONDARY, "lw": 1})
    ax.set_xlabel("打乱该特征后测试集 AUC 的下降")
    horizontal_grid(ax)
    titles(fig, title, subtitle)
    return fig


def plot_uplift(effects, mde_pp, title, subtitle):
    """每层的回流提升（点）和 95% CI（线）；0 线和事前约定的 +5pp 都画成参考线。"""
    e = effects.iloc[::-1].reset_index(drop=True)
    names = [TIER_CN[t] for t in e["value_tier"]]
    fig, ax = plt.subplots(figsize=(8.5, 3.6))
    ax.hlines(range(len(e)), e["ci_low_pp"], e["ci_high_pp"], color=ACCENT, lw=2)
    ax.plot(e["uplift_pp"], range(len(e)), "o", ms=9, color=ACCENT, mec="white", mew=2)
    for i, r in e.iterrows():
        ax.annotate(f"{r['uplift_pp']:+.1f} pp", (r["ci_high_pp"], i), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=9, color=TEXT_PRIMARY)
    ax.set_yticks(range(len(e)), names)
    ax.axvline(0, color=TEXT_SECONDARY, lw=1.5, ls=(0, (6, 4)))
    add_reference_line(ax, mde_pp, f"事前约定的最小有意义提升 +{mde_pp:.0f}pp", axis="x")
    ax.set_xlabel("14 天回流率：实验组减对照组（pp，95% CI）")
    horizontal_grid(ax)
    ax.margins(x=0.12, y=0.15)
    titles(fig, title, subtitle)
    return fig


def plot_cost_per_returner(econ, cac_refs, title, subtitle):
    """每多召回 1 个用户花的券钱（只画提升显著的层），对照买 1 个新注册用户的 CAC（参考线）。"""
    d = econ.dropna(subset=["cost_per_incremental_returner_usd"])
    d = d[d["value_tier"] != "all"]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    bars = ax.barh([TIER_CN[t] for t in d["value_tier"]], d["cost_per_incremental_returner_usd"], height=0.4,
                   color=ACCENT)
    for b in bars:   # 数字写在柱子里面（白字），避免和右边的 CAC 参考线挤在一起
        ax.annotate(f"${b.get_width():.2f}", xy=(b.get_width(), b.get_y() + b.get_height() / 2), xytext=(-5, 0),
                    textcoords="offset points", ha="right", va="center", fontsize=9.5, color="white",
                    fontweight="bold")
    for name, value in cac_refs.items():
        add_reference_line(ax, value, f"{name} ${value:.2f}", axis="x")
    ax.set_xlabel("券成本 ÷ 增量回流人数（美元/人）")
    horizontal_grid(ax)
    ax.margins(x=0.25)
    fig.subplots_adjust(top=0.8)     # 顶部留出两行副标题 + 参考线名称的位置，避免互相压住
    titles(fig, title, subtitle)
    return fig
