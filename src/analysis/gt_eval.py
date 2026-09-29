"""与真值对照（只有模拟数据才能做）：把各专题分析的结论和模拟器预埋的标准答案逐项比对。

背景：真实工作里没有"标准答案"，分析方法靠不靠谱只能靠逻辑和经验判断。
模拟数据的好处是答案已知，所以能**量化**回答"这套方法能不能找到问题、估得准不准"。

纪律（评估时必须守住）：
- 整个 src/analysis/ 里只有这个文件读 gt schema；其他模块和 notebook 的分析部分一律不碰；
- 这里的函数只**接收**分析结果做比对，不反过来影响分析（不用真值挑特征、调阈值、选模型）；
- notebook 里只在最后的「与真值对照」一节调用本模块（tests/test_analysis.py 会检查）。
"""
import numpy as np
import pandas as pd

# 流失模型特征 ↔ 生成器里的流失驱动（GT4）。expected_sign = 该特征在"流失"回归里应有的系数符号
DRIVER_MAP = [("inactivity_gap", "days_since_open", +1, "越久没打开 → 越容易流失"),
              ("biometric_not_enabled", "bio_enabled", -1, "开了生物识别 → 更不容易流失"),
              ("bridge_failure", "failed_bridge_total", +1, "跨链失败越多 → 越容易流失"),
              ("fee_shock", "max_cost_ratio", +1, "单笔成本占比越高 → 越容易流失"),
              ("net_worth_decline", "nw_change_14d", -1, "净值跌得越多（变化越负）→ 越容易流失")]


def _q(con, sql):
    return con.execute(sql).df()


def incident_truth(con, gt_id):
    """GT2 / GT6 的真实范围：起止时间、系统、注册方式、版本、漏斗步骤、错误码。"""
    return _q(con, f"SELECT * FROM gt.incidents WHERE gt_id = '{gt_id}'").iloc[0]


def incident_impact_truth(con):
    return _q(con, "SELECT * FROM gt.incident_impact ORDER BY incident_id, segment, metric")


def detection_compare(con, inc, root):
    """GT2：检出的起止日期、根因链路 vs 真值。lag_days = 检出日 − 真实开始日。"""
    t = incident_truth(con, "GT2")
    rows = [{"item": "start_date", "estimate": inc["start"].strftime("%Y-%m-%d"),
             "truth": t["start_ts"].strftime("%Y-%m-%d %H:%M"), "lag_days": (inc["start"] - t["start_ts"].normalize()).days},
            {"item": "end_date", "estimate": inc["end"].strftime("%Y-%m-%d"),
             "truth": t["end_ts"].strftime("%Y-%m-%d %H:%M"), "lag_days": (inc["end"] - t["end_ts"].normalize()).days}]
    for key in ("device_os", "signup_method", "app_version", "funnel_step", "error_code"):
        rows.append({"item": key, "estimate": root[key], "truth": t[key], "lag_days": np.nan})
    out = pd.DataFrame(rows)
    out["match"] = [abs(r.lag_days) <= 1 if r.item.endswith("date") else r.estimate == r.truth
                    for r in out.itertuples()]
    return out


def impact_compare(con, impact):
    """GT2 影响：我们估的 D1（注册成功者）基线/事故期 vs 真值（真值用的也是前后各 14 天同人群）。"""
    t = incident_impact_truth(con)
    t = t[(t["incident_id"] == 1) & (t["segment"] == "Android+phone")].set_index("metric")
    est = impact.set_index("metric")["value"]
    pairs = [("completion_rate_baseline", "register_completion_rate", "baseline_value"),
             ("completion_rate_window", "register_completion_rate", "incident_value"),
             ("d1_per_registered_baseline", "d1_retention", "baseline_value"),
             ("d1_per_registered_window", "d1_retention", "incident_value")]
    return pd.DataFrame([{"metric": e, "estimate": est[e], "truth": t.at[m, col],
                          "abs_error_pp": 100 * abs(est[e] - t.at[m, col])} for e, m, col in pairs])


def shock_compare(con, win, behavior):
    """GT6：从市场指数找到的大跌周 vs 真值；DAU、人均充值/提现笔数的变化 vs 真值。"""
    t = incident_truth(con, "GT6")
    imp = incident_impact_truth(con)
    imp = imp[imp["incident_id"] == 2].set_index("metric")
    b = behavior.set_index("metric")
    rows = [{"item": "start_date", "estimate": win["start"].strftime("%Y-%m-%d"),
             "truth": t["start_ts"].strftime("%Y-%m-%d"), "abs_error": abs((win["start"] - t["start_ts"]).days)},
            {"item": "end_date", "estimate": win["end"].strftime("%Y-%m-%d"),
             "truth": (t["end_ts"] - pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
             "abs_error": abs((win["end"] - (t["end_ts"] - pd.Timedelta(days=1))).days)}]
    for m in ("dau", "deposit_tx_per_dau", "withdraw_tx_per_dau"):
        rows.append({"item": f"{m}_change_pct", "estimate": round(b.at[m, "change_pct"], 2),
                     "truth": round(imp.at[m, "diff_pct"], 2), "abs_error": abs(b.at[m, "change_pct"] - imp.at[m, "diff_pct"])})
    return pd.DataFrame(rows)


def experiment_compare(con, effects):
    """GT5：每层估计的提升与 95% CI vs 反事实算出的真实提升；true_in_ci = 真值落在区间里。"""
    t = _q(con, "SELECT value_tier, true_uplift_pp, designed_uplift_pp FROM gt.experiment_truth")
    out = effects[effects["value_tier"] != "all"][["value_tier", "uplift_pp", "ci_low_pp", "ci_high_pp"]]
    out = out.merge(t, on="value_tier")
    out["abs_error_pp"] = (out["uplift_pp"] - out["true_uplift_pp"]).abs()
    out["true_in_ci"] = (out["ci_low_pp"] <= out["true_uplift_pp"]) & (out["true_uplift_pp"] <= out["ci_high_pp"])
    return out


def channel_compare(con, ltv):
    """GT3：各渠道 LTV90/CAC 估计 vs 真值（organic 没有买量成本，不比）。"""
    t = _q(con, "SELECT channel, ltv90_to_cac, d30_retention_pct FROM gt.channel_truth")
    out = ltv[["channel", "ltv_to_cac", "d30_retention"]].merge(t, on="channel")
    out = out.dropna(subset=["ltv_to_cac"]).rename(columns={"ltv_to_cac": "estimate", "ltv90_to_cac": "truth"})
    out["abs_error"] = (out["estimate"] - out["truth"]).abs()
    out["rank_estimate"] = out["estimate"].rank(ascending=False).astype(int)
    out["rank_truth"] = out["truth"].rank(ascending=False).astype(int)
    return out.reset_index(drop=True)


def aha_compare(con, estimates):
    """GT1：直接差距 vs 真值；控制混杂后的 ATT vs 真实因果效应（causal_att_pp）。差值 = 残余选择偏差。"""
    t = _q(con, "SELECT * FROM gt.aha_effect WHERE metric = 'd30'").iloc[0]
    e = estimates.set_index("model")["att_pp"]
    rows = [("naive_gap_pp", e["naive"], t["naive_gap_pp"], "直接对比 vs 真实直接差距"),
            ("adjusted_pre_att_pp", e["adjusted_pre"], t["causal_att_pp"], "只控制画像变量 vs 真实因果效应"),
            ("adjusted_att_pp", e["adjusted"], t["causal_att_pp"], "再控制早期投入度 vs 真实因果效应"),
            ("true_selection_pp", np.nan, t["selection_pp"], "真值：直接差距里属于选择偏差的部分")]
    out = pd.DataFrame(rows, columns=["quantity", "estimate", "truth", "note"])
    out["bias_pp"] = out["estimate"] - out["truth"]
    return out


def churn_driver_compare(con, drivers, importance):
    """GT4：每个预埋的流失驱动 → 对应特征的回归系数方向、显著性、置换重要性排名。"""
    t = _q(con, "SELECT driver, logit_effect FROM gt.churn_drivers").set_index("driver")["logit_effect"]
    d = drivers.set_index("feature")
    imp = importance.set_index("feature")["rank"]
    rows = []
    for driver, feat, sign, meaning in DRIVER_MAP:
        coef, p = d.at[feat, "coef"], d.at[feat, "p_value"]
        rows.append({"gt_driver": driver, "gt_logit_effect_on_activity": t[driver], "feature": feat,
                     "expected_sign": sign, "coef": coef, "p_value": p, "permutation_rank": int(imp[feat]),
                     "recovered": bool(np.sign(coef) == sign and p < 0.05), "meaning": meaning})
    return pd.DataFrame(rows)
