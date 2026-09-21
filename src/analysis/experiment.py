"""召回实验分析：对已流失用户发"推送 + 跨链服务费减免券"，到底带来了多少增量回流、增量收入，值不值得上线？

背景：召回要花钱，只有"因为券才回来"的增量才值得付费。分析顺序（与实验前约定的一致）：
1. 事前功效：用实验前的历史数据估计各层的自然回流率 → 检测 +5pp 每组需要多少人 → 和实际人数比；
2. 随机化检查：SRM（两组人数是否符合 50/50），不通过就不看结果；
3. 主指标：14 天回流率（[分组时刻, +14 天) 有 app_open），两比例 z 检验 + 95% CI，按价值层分层；
4. 护栏：人均净手续费不能明显下降、人均提现不能明显上升（数据里没有退订/投诉事件，见 notebook 05）；
5. 经济账：增量净手续费（已扣券成本）、每多召回 1 人花多少券钱、ROI。
统计公式在 experiment_stats.py（手写 + 测试对账），这里负责取数和组装结果表。
注意：处理是"推送 + 券"的捆绑，没有"只推送"的组，所以测到的提升属于这个组合，不能全部算在券头上。
"""
import numpy as np
import pandas as pd

from config import (CHURN_INACTIVE_DAYS, EXP_ALPHA, EXP_MDE, EXP_POWER, RETURN_WINDOW_DAYS, VALUE_TIER_HIGH_MIN_USD,
                    VALUE_TIER_MID_MIN_USD)
from src.analysis import experiment_stats as XS

TIERS = ["high", "mid", "low"]

OUTCOME_SQL = """
WITH a AS (SELECT user_id, exp_group, value_tier, assigned_ts,
                  assigned_ts + to_days(CAST($w AS INTEGER)) AS window_end
           FROM exp_assignment),
ret AS (SELECT DISTINCT a.user_id FROM a
        JOIN events e ON e.user_id = a.user_id AND e.event_name = 'app_open'
         AND e.event_ts >= a.assigned_ts AND e.event_ts < a.window_end),
money AS (SELECT a.user_id,
                 SUM(t.fee_usd)                         AS gross_fee_usd,     -- 标价服务费（毛收入）
                 SUM(t.coupon_discount_usd)             AS coupon_cost_usd,   -- 券实际抵扣 = 活动成本
                 SUM(t.fee_usd - t.coupon_discount_usd) AS net_fee_usd,       -- 净收入（已扣券）
                 SUM(CASE WHEN t.tx_type = 'withdraw' THEN t.amount_usd ELSE 0 END) AS withdraw_usd,
                 SUM(CASE WHEN t.tx_type = 'deposit' THEN t.amount_usd
                          WHEN t.tx_type = 'withdraw' THEN -t.amount_usd ELSE 0 END) AS net_deposit_usd
          FROM a JOIN transactions t ON t.user_id = a.user_id AND t.status = 'success'
           AND t.tx_ts >= a.assigned_ts AND t.tx_ts < a.window_end
          GROUP BY a.user_id)
SELECT a.user_id, a.exp_group, a.value_tier,
       CASE WHEN ret.user_id IS NULL THEN 0 ELSE 1 END AS returned,
       COALESCE(m.gross_fee_usd, 0) AS gross_fee_usd, COALESCE(m.coupon_cost_usd, 0) AS coupon_cost_usd,
       COALESCE(m.net_fee_usd, 0) AS net_fee_usd, COALESCE(m.withdraw_usd, 0) AS withdraw_usd,
       COALESCE(m.net_deposit_usd, 0) AS net_deposit_usd
FROM a LEFT JOIN ret USING (user_id) LEFT JOIN money m USING (user_id)
ORDER BY a.user_id
"""

BASELINE_SQL = """
WITH p AS (SELECT CAST($d AS TIMESTAMP) AS d),
last_open AS (SELECT e.user_id, MAX(e.event_ts) AS last_ts FROM events e, p
              WHERE e.event_name = 'app_open' AND e.event_ts < p.d GROUP BY e.user_id),
dep AS (SELECT t.user_id, SUM(t.amount_usd) AS dep FROM transactions t, p
        WHERE t.tx_type = 'deposit' AND t.status = 'success' AND t.tx_ts < p.d GROUP BY t.user_id),
elig AS (   -- 与实验入组规则相同：伪分组日之前连续 silent 天没打开（且已注册）
    SELECT u.user_id, COALESCE(dep.dep, 0) AS dep
    FROM users u JOIN last_open l USING (user_id) LEFT JOIN dep USING (user_id), p
    WHERE u.is_registered AND CAST(l.last_ts AS DATE) <= CAST(p.d AS DATE) - CAST($silent AS INTEGER) - 1),
ret AS (SELECT DISTINCT e.user_id FROM events e, p WHERE e.event_name = 'app_open'
        AND e.event_ts >= p.d AND e.event_ts < p.d + to_days(CAST($w AS INTEGER)))
SELECT CASE WHEN dep >= $high THEN 'high' WHEN dep >= $mid THEN 'mid' ELSE 'low' END AS value_tier,
       COUNT(*) AS n_eligible, AVG(CASE WHEN ret.user_id IS NULL THEN 0.0 ELSE 1.0 END) AS return_rate
FROM elig LEFT JOIN ret USING (user_id) GROUP BY 1
"""


def user_outcomes(con, window_days=RETURN_WINDOW_DAYS):
    """每个入组用户一行：组别、价值层、窗口内是否回流、窗口内的毛/净手续费、券成本、提现、净充值。"""
    return con.execute(OUTCOME_SQL, {"w": int(window_days)}).df()


def pre_period_baseline(con, pseudo_date, silent_days=CHURN_INACTIVE_DAYS, window_days=RETURN_WINDOW_DAYS):
    """实验前的"伪实验"：在 pseudo_date 用同样的入组/分层规则圈人，看 14 天自然回流率（没有任何干预）。"""
    df = con.execute(BASELINE_SQL, {"d": str(pseudo_date), "silent": int(silent_days), "w": int(window_days),
                                    "high": VALUE_TIER_HIGH_MIN_USD, "mid": VALUE_TIER_MID_MIN_USD}).df()
    return df.set_index("value_tier").loc[TIERS].reset_index()


def power_table(baseline, outcomes, mde=EXP_MDE, alpha=EXP_ALPHA, power=EXP_POWER):
    """每层：按事前基线回流率检测 +mde 需要的每组人数 vs 实际每组人数，以及实际人数能测出的最小提升。"""
    sizes = outcomes.groupby(["value_tier", "exp_group"]).size().unstack()
    rows = []
    for _, b in baseline.iterrows():
        t = b["value_tier"]
        n_min = int(sizes.loc[t].min())
        rows.append({"value_tier": t, "baseline_return_rate": b["return_rate"], "mde_pp": 100 * mde,
                     "n_required_per_arm": XS.sample_size_two_prop(b["return_rate"], b["return_rate"] + mde,
                                                                   alpha, power),
                     "n_control": int(sizes.loc[t, "control"]), "n_treatment": int(sizes.loc[t, "treatment"]),
                     "achievable_mde_pp": 100 * XS.mde_two_prop(b["return_rate"], n_min, alpha, power)})
    out = pd.DataFrame(rows)
    out["enough_power"] = out[["n_control", "n_treatment"]].min(axis=1) >= out["n_required_per_arm"]
    return out


def srm_table(outcomes):
    """全体和每层的 SRM 检查。srm_flag=True（p < 0.001，业界常用的严格阈值）说明随机化可能有问题。"""
    rows = []
    for name, g in [("all", outcomes)] + [(t, outcomes[outcomes["value_tier"] == t]) for t in TIERS]:
        n_t, n_c = int((g["exp_group"] == "treatment").sum()), int((g["exp_group"] == "control").sum())
        r = XS.srm_test(n_t, n_c)
        rows.append({"segment": name, "n_treatment": n_t, "n_control": n_c, "share_treatment": n_t / (n_t + n_c),
                     "chi2": r["chi2"], "p_value": r["p_value"], "srm_flag": r["p_value"] < 0.001})
    return pd.DataFrame(rows)


def tier_effects(outcomes, alpha=EXP_ALPHA):
    """主指标：每层（和全体）的回流率、提升（pp）、95% CI、z、p 值，以及三个分层检验的 Holm 校正 p 值。"""
    rows = []
    for name in TIERS + ["all"]:
        g = outcomes if name == "all" else outcomes[outcomes["value_tier"] == name]
        t, c = g[g["exp_group"] == "treatment"], g[g["exp_group"] == "control"]
        r = XS.two_prop_ztest(int(t["returned"].sum()), len(t), int(c["returned"].sum()), len(c), alpha)
        rows.append({"value_tier": name, "n_treatment": len(t), "n_control": len(c),
                     "return_treatment": r["p_t"], "return_control": r["p_c"], "uplift_pp": 100 * r["diff"],
                     "ci_low_pp": 100 * r["ci_low"], "ci_high_pp": 100 * r["ci_high"],
                     "se_pp": 100 * r["se"], "z": r["z"], "p_value": r["p_value"]})
    out = pd.DataFrame(rows)
    tiers = out["value_tier"].isin(TIERS)
    p_adj, reject = XS.holm_adjust(out.loc[tiers, "p_value"], alpha)
    out.loc[tiers, "p_holm"] = p_adj
    out.loc[tiers, "significant_holm"] = reject
    return out


def heterogeneity_test(effects):
    """三层的提升是否相同？Cochran's Q：Q = Σ wᵢ(dᵢ − d̄)²，wᵢ = 1/SEᵢ²，自由度 = 层数 − 1。"""
    from scipy import stats
    e = effects[effects["value_tier"].isin(TIERS)]
    w = 1 / e["se_pp"] ** 2
    d_bar = (w * e["uplift_pp"]).sum() / w.sum()
    q = float((w * (e["uplift_pp"] - d_bar) ** 2).sum())
    return {"q": q, "df": len(e) - 1, "p_value": float(stats.chi2.sf(q, len(e) - 1)), "pooled_uplift_pp": d_bar}


def guardrail_table(outcomes, metrics=("net_fee_usd", "withdraw_usd", "net_deposit_usd"), alpha=EXP_ALPHA):
    """护栏指标：每层每个金额指标的人均值（实验组 − 对照组）、95% CI、p 值（Welch t）。"""
    rows = []
    for name in TIERS + ["all"]:
        g = outcomes if name == "all" else outcomes[outcomes["value_tier"] == name]
        t, c = g[g["exp_group"] == "treatment"], g[g["exp_group"] == "control"]
        for m in metrics:
            r = XS.welch_diff(t[m], c[m], alpha)
            rows.append({"value_tier": name, "metric": m, "mean_treatment": t[m].mean(),
                         "mean_control": c[m].mean(), "diff": r["diff"], "ci_low": r["ci_low"],
                         "ci_high": r["ci_high"], "p_value": r["p_value"]})
    return pd.DataFrame(rows)


def economics_table(outcomes, effects, alpha=EXP_ALPHA):
    """经济账（每层 + 全体），全部以"每个实验组用户"为单位，再乘实验组人数得到总额。

    - 增量毛手续费 = 实验组人均标价服务费 − 对照组人均；券成本 = 实验组人均实际抵扣额；
    - 增量净手续费 = 实验组人均 (fee − 券抵扣) − 对照组人均 → 券成本已经扣掉了；
    - ROI = 增量净手续费总额 / 券成本总额（> 0 才算"券钱赚回来了"）；
    - 每多召回 1 人的券成本 = 券成本总额 / (提升 × 实验组人数)。提升不显著的层这个数没有意义（记空）。
    """
    eff = effects.set_index("value_tier")
    rows = []
    for name in TIERS + ["all"]:
        g = outcomes if name == "all" else outcomes[outcomes["value_tier"] == name]
        t, c = g[g["exp_group"] == "treatment"], g[g["exp_group"] == "control"]
        net = XS.welch_diff(t["net_fee_usd"], c["net_fee_usd"], alpha)
        cost = float(t["coupon_cost_usd"].sum())
        incr_returners = eff.loc[name, "uplift_pp"] / 100 * len(t)
        significant = eff.loc[name, "ci_low_pp"] > 0
        rows.append({
            "value_tier": name, "n_treatment": len(t), "coupon_cost_total_usd": cost,
            "coupon_cost_per_treated_usd": cost / len(t),
            "redeem_rate_treatment": float((t["coupon_cost_usd"] > 0).mean()),
            "incr_gross_fee_per_treated_usd": t["gross_fee_usd"].mean() - c["gross_fee_usd"].mean(),
            "incr_net_fee_per_treated_usd": net["diff"], "incr_net_fee_ci_low": net["ci_low"],
            "incr_net_fee_ci_high": net["ci_high"], "incr_net_fee_total_usd": net["diff"] * len(t),
            "roi": net["diff"] * len(t) / cost if cost > 0 else np.nan,
            "incremental_returners": incr_returners,
            "cost_per_incremental_returner_usd": cost / incr_returners if significant else np.nan,
        })
    return pd.DataFrame(rows)


def launch_plan(outcomes, effects, economics, plans=(("all_tiers", TIERS), ("high_mid_only", ["high", "mid"]))):
    """上线方案对比：假设对"本次入组规模"的全部流失用户（两组合计）都发券，按实验估计的每层提升和人均券成本推算。

    提升不显著的层（低价值层）仍按点估计计入——它几乎为 0，计入只会让"全量发"的方案显得更好，结论偏保守。
    """
    n = outcomes.groupby("value_tier").size()
    eff = effects.set_index("value_tier")["uplift_pp"] / 100
    cost = economics.set_index("value_tier")["coupon_cost_per_treated_usd"]
    rows = []
    for name, tiers in plans:
        users = int(n[tiers].sum())
        returners = float((eff[tiers] * n[tiers]).sum())
        spend = float((cost[tiers] * n[tiers]).sum())
        rows.append({"plan": name, "tiers": "+".join(tiers), "users_targeted": users,
                     "expected_incremental_returners": returners, "expected_coupon_cost_usd": spend,
                     "cost_per_incremental_returner_usd": spend / returners})
    return pd.DataFrame(rows)


def breakeven_uplift(economics, cac_refs):
    """成本收益规则推出来的"最小值得做的提升"：每多召回 1 人的券成本 = 人均券成本 ÷ 提升，
    要它不超过某个获客成本（CAC），提升至少要 人均券成本 ÷ CAC。

    这是**事后示意**：用本次实验实际的人均券成本近似（券成本本身随回流人数变化，提升越小、成本也略低）。
    真实工作中应在实验前用历史用券率估计人均券成本，再按这个规则定 MDE。
    """
    rows = []
    for _, r in economics[economics["value_tier"].isin(TIERS)].iterrows():
        row = {"value_tier": r["value_tier"], "coupon_cost_per_treated_usd": r["coupon_cost_per_treated_usd"]}
        for name, cac in cac_refs.items():
            row[f"breakeven_uplift_pp_vs_{name}"] = 100 * r["coupon_cost_per_treated_usd"] / cac
        rows.append(row)
    return pd.DataFrame(rows)


def holdout_plan(outcomes_long, users_per_wave, tiers=("high", "mid"), holdout_shares=(0.10, 0.50),
                 waves=(1, 4, 8, 16), metric="net_fee_usd", alpha=EXP_ALPHA, power=EXP_POWER):
    """长期对照组（holdout）方案：上线后每一波都留 holdout_share 的人不发券，累计几波后比较人均净手续费。

    能测出的最小差异 MDE = (z_{1−α/2} + z_{power}) × 标准差 × √(1/n_holdout + 1/n_treated)，
    标准差用实验里较长窗口（outcomes_long）的对照组估计。把 MDE 和人均券成本比：
    MDE 比人均券成本还大，说明"券钱有没有赚回来"这个问题，靠这个规模的 holdout 还回答不了。
    waves_needed = MDE 降到人均券成本所需的波数（MDE 和 √波数 成反比）。
    """
    from scipy import stats
    g = outcomes_long[outcomes_long["value_tier"].isin(tiers)]
    sd = float(g.loc[g["exp_group"] == "control", metric].std(ddof=1))
    t = g[g["exp_group"] == "treatment"]
    cost_per_treated = float(t["coupon_cost_usd"].sum() / len(t))
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    rows = []
    for h in holdout_shares:
        mde_one_wave = z * sd * np.sqrt(1 / (h * users_per_wave) + 1 / ((1 - h) * users_per_wave))
        needed = int(np.ceil((mde_one_wave / cost_per_treated) ** 2))
        for w in waves:
            mde = mde_one_wave / np.sqrt(w)
            rows.append({"holdout_share": h, "waves": w, "n_holdout": round(h * users_per_wave * w),
                         "n_treated": round((1 - h) * users_per_wave * w), "metric_sd_usd": sd,
                         "mde_usd_per_user": mde, "coupon_cost_per_treated_usd": cost_per_treated,
                         "mde_to_coupon_cost": mde / cost_per_treated, "waves_needed": needed})
    return pd.DataFrame(rows)
