"""A/B 实验的统计工具：样本量、两比例 z 检验、SRM 检查、均值差（Welch）、多重比较校正。

背景：召回实验要回答"券到底有没有用、有多大用、结论有多可靠"。
这些公式很常用，所以这里**手写**（每一步都能对上课本），再在测试里和 statsmodels / scipy 对账：
- 实验前：每组要多少人？（sample_size_two_prop）现有人数能测出多小的提升？（mde_two_prop）
- 实验后先查随机化有没有坏：两组人数是否符合 50/50（srm_test）
- 主指标：回流率之差的 z 检验 + 置信区间（two_prop_ztest）
- 护栏指标（人均手续费、人均提现）是金额，用 Welch t 检验（welch_diff）
- 同时看了好几个检验 → Holm 校正（holm_adjust），否则"总能找到一个显著的"。
"""
import numpy as np
from scipy import stats
from statsmodels.stats.multitest import multipletests


def two_prop_ztest(x_t, n_t, x_c, n_c, alpha=0.05):
    """实验组 x_t/n_t vs 对照组 x_c/n_c 的回流率之差。

    为什么检验和置信区间用两种标准误：
    - 检验的原假设是"两组一样"，所以在原假设下用两组合并的比例 p̄ 算标准误（pooled）；
    - 置信区间是在估计"差是多少"，不再假设两组一样，所以用各自的比例算（unpooled / Wald）。
    """
    p_t, p_c = x_t / n_t, x_c / n_c
    diff = p_t - p_c
    p_pool = (x_t + x_c) / (n_t + n_c)
    se0 = np.sqrt(p_pool * (1 - p_pool) * (1 / n_t + 1 / n_c))
    z = diff / se0 if se0 > 0 else 0.0
    p_value = 2 * stats.norm.sf(abs(z))                         # 双侧
    se = np.sqrt(p_t * (1 - p_t) / n_t + p_c * (1 - p_c) / n_c)
    z_crit = stats.norm.ppf(1 - alpha / 2)                      # α=0.05 时是 1.96
    return {"p_t": p_t, "p_c": p_c, "diff": diff, "se_pooled": se0, "z": z, "p_value": p_value,
            "se": se, "ci_low": diff - z_crit * se, "ci_high": diff + z_crit * se}


def sample_size_two_prop(p1, p2, alpha=0.05, power=0.80):
    """每组需要的人数（双侧检验，Fleiss 公式，不加连续性校正）。

    n = [z_{1-α/2}·sqrt(2·p̄·q̄) + z_{1-β}·sqrt(p1·q1 + p2·q2)]² / (p2 − p1)²
    第一项对应"原假设下的波动"，第二项对应"备择假设下的波动"。结果向上取整（人数不能是小数）。
    """
    z_a, z_b = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    p_bar = (p1 + p2) / 2
    num = z_a * np.sqrt(2 * p_bar * (1 - p_bar)) + z_b * np.sqrt(p1 * (1 - p1) + p2 * (1 - p2))
    return int(np.ceil(num ** 2 / (p2 - p1) ** 2))


def mde_two_prop(p1, n_per_arm, alpha=0.05, power=0.80):
    """每组 n 人时，能以给定功效检测到的最小提升（绝对值）。用二分法反解样本量公式。"""
    lo, hi = 1e-6, 1 - p1 - 1e-6
    for _ in range(100):                    # 样本量随提升单调递减 → 二分法一定收敛
        mid = (lo + hi) / 2
        if sample_size_two_prop(p1, p1 + mid, alpha, power) > n_per_arm:
            lo = mid
        else:
            hi = mid
    return hi


def srm_test(n_a, n_b, ratio_a=0.5):
    """样本比例失衡（Sample Ratio Mismatch）检查：卡方拟合优度检验。

    设计是 50/50，实际人数偏离太多（p 很小）说明分流、埋点或数据管道出了问题，
    这时效应估计不可信，应该先查问题、不看结果。
    """
    n = n_a + n_b
    expected = np.array([n * ratio_a, n * (1 - ratio_a)])
    observed = np.array([n_a, n_b])
    chi2 = float(((observed - expected) ** 2 / expected).sum())
    return {"chi2": chi2, "p_value": float(stats.chi2.sf(chi2, df=1))}


def welch_diff(a, b, alpha=0.05):
    """两组金额（a − b）的均值差、置信区间、p 值。用 Welch t：不假设两组方差相同。

    金额类指标长尾严重（少数人贡献大部分手续费），所以置信区间通常很宽——这本身就是结论的一部分。
    """
    a, b = np.asarray(a, float), np.asarray(b, float)
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    se = np.sqrt(va + vb)
    dof = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))   # Welch–Satterthwaite 自由度
    diff = a.mean() - b.mean()
    t_crit = stats.t.ppf(1 - alpha / 2, dof)
    p_value = 2 * stats.t.sf(abs(diff / se), dof) if se > 0 else 1.0
    return {"diff": diff, "se": se, "ci_low": diff - t_crit * se, "ci_high": diff + t_crit * se,
            "p_value": p_value}


def holm_adjust(p_values, alpha=0.05):
    """Holm 校正：同时做 m 个检验时，控制"至少错报一个"的概率 ≤ α。比 Bonferroni 稍宽松，同样稳妥。"""
    reject, p_adj, _, _ = multipletests(np.asarray(p_values, float), alpha=alpha, method="holm")
    return p_adj, reject
