"""流失定义：用回流概率曲线选 k（连续 k 天不打开 App 算流失），而不是拍脑袋。

背景：
    "流失"定义太短（例如 3 天），会把只是出门旅行的人算成流失，召回券发给了本来就会回来的人，钱白花；
    定义太长（例如 60 天），等我们确认他流失时，他可能已经卸载了，召回不回来。
    所以要看数据：已经沉默 k 天的人，之后 14 天里自己回来的概率 P(k) 有多大。

两种选法（都在这里实现，notebook 01 里对比）：
1. 拐点法（knee）：在曲线上找"从陡变平"的那个点。只有曲线真的有明显拐点时才可靠——
   如果拐点位置随着画图范围（k 取到 30 还是 60）一起移动，说明曲线没有真正的拐点。
2. 业务规则法：最小的 k，使得 P(k) < 阈值（默认 20%，即"被判为流失的人里，至少 80% 两周内确实不会自己回来"）。
   阈值是业务取舍：阈值越低，误判越少，但确认流失越晚。阈值放在 config.CHURN_RETURN_THRESHOLD。
输入是 sql/08_return_curve.sql 的结果（outputs/tables/sql_08_return_curve.csv）。
"""
import numpy as np
import pandas as pd

K_COL, P_COL = "inactive_days_k", "p_return_14d"


def choose_churn_k(curve, threshold, k_col=K_COL, p_col=P_COL):
    """业务规则：最小的 k，使得沉默 k 天后 14 天内的回流概率 < threshold。曲线从未低于阈值时报错。"""
    below = curve.loc[curve[p_col] < threshold, k_col]
    if below.empty:
        raise ValueError(f"回流概率始终 ≥ {threshold:.0%}，在已有的 k 范围内选不出流失定义")
    return int(below.min())


def knee_k(curve, k_max, k_col=K_COL, p_col=P_COL):
    """拐点法（Kneedle 思路）：把 k ≤ k_max 的曲线横纵都缩放到 [0,1]，
    找离"首尾连线"最远的点。对下降、下凸的曲线，这个点就是"从陡变平"的位置。"""
    c = curve[curve[k_col] <= k_max].sort_values(k_col)
    k, p = c[k_col].to_numpy(float), c[p_col].to_numpy(float)
    x = (k - k.min()) / (k.max() - k.min())
    y = (p - p.min()) / (p.max() - p.min())
    # 首尾连线是从 (0,1) 到 (1,0) 的直线 y = 1 − x；曲线在它下方的竖直距离 = (1 − x) − y
    return int(k[np.argmax((1 - x) - y)])


def churn_k_table(curve, threshold, knee_ranges=(30, 45, 60), reference_k=None):
    """把几种选法放在一张表里对比：业务规则、不同范围下的拐点、（可选）实验入组规则用的 k。"""
    by_k = curve.set_index(K_COL)
    rows = [{"method": "threshold_rule", "k": choose_churn_k(curve, threshold),
             "note": f"最小的 k，使 14 天回流概率 < {threshold:.0%}（选定）"}]
    for k_max in knee_ranges:
        rows.append({"method": f"knee_k_max_{k_max}", "k": knee_k(curve, k_max),
                     "note": f"拐点法，只看 k ≤ {k_max}"})
    if reference_k is not None:
        rows.append({"method": "experiment_entry_rule", "k": int(reference_k),
                     "note": "召回实验的入组规则（实验开始前设定，不是本分析选的）"})
    out = pd.DataFrame(rows)
    out["p_return_14d"] = out["k"].map(by_k[P_COL])
    out["at_risk"] = out["k"].map(by_k["at_risk"])
    out["threshold"] = threshold
    return out[["method", "k", "p_return_14d", "at_risk", "threshold", "note"]]


def marginal_drop_pp(curve):
    """多等 1 天能让回流概率再降多少个百分点（pp）。降幅越来越小但没有突然变平 → 没有明显拐点。"""
    c = curve.sort_values(K_COL)
    return pd.DataFrame({K_COL: c[K_COL].iloc[1:].to_numpy(),
                         "drop_pp_vs_prev_k": -100 * np.diff(c[P_COL].to_numpy())})
