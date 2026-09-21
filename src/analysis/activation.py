"""激活关键行为（GT1, aha moment）：注册后 72 小时内做完哪些事的人留得住？这是因果还是选择偏差？

背景：产品想把新手引导改成"逼用户 72 小时内完成首充 + 开生物识别 + 做恢复备份"。
数据显示做完这三件事的人 D30 留存高得多——但这能说明"让更多人做完，留存就会涨"吗？不一定：
**本来就更投入的人，既更愿意做完这三件事，也本来就更会留下**（选择偏差 / 混杂）。

分析分三步：
1. 分组对比：8 种"做了哪几件"的组合各自的 D30（找出最强的组合）；
2. 逻辑回归控制混杂（statsmodels）：控制渠道、地区、系统、注册方式、注册周，再加"早期投入度"代理变量，
   用 g-computation 把系数换算成"aha 组如果没做完 aha，D30 会低多少个百分点"（ATT，单位 pp）；
3. 承认局限：控制变量只能控制"看得见的"差异；看不见的投入度/动机控制不了（估计偏高），
   同期测量的投入度变量又可能"控制过度"（估计偏低）→ 回归给不出可靠的因果数字。
   要知道真实因果效应，只能做实验（见 encouragement_design）。

结果口径：D30 = 完成注册日 + 30 天当天有 app_open；W4 = 第 28–34 天任意一天活跃。
人群：完成注册且第 34 天已可观察的用户（右删失）。
"""
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from config import ACTIVATION_OUTCOME_DAY, ACTIVATION_WINDOW_HOURS
from src.analysis import experiment_stats as XS
from src.analysis.data_access import last_day

AHA_SQL = """
WITH u AS (
    SELECT user_id, register_complete_ts AS t0, CAST(register_complete_ts AS DATE) AS d0,
           channel, country_tier, device_os, signup_method
    FROM users WHERE is_registered AND CAST(register_complete_ts AS DATE) <= CAST($cutoff AS DATE)
),
e AS (
    SELECT u.user_id,
           MAX(CASE WHEN ev.event_name = 'biometric_enabled' AND ev.event_ts < u.t0 + to_hours(CAST($h AS INTEGER))
                    THEN 1 ELSE 0 END) AS bio_72h,
           MAX(CASE WHEN ev.event_name = 'backup_completed' AND ev.event_ts < u.t0 + to_hours(CAST($h AS INTEGER))
                    THEN 1 ELSE 0 END) AS backup_72h,
           COUNT(CASE WHEN ev.event_name = 'app_open' AND ev.event_ts < u.t0 + to_hours(CAST($h AS INTEGER))
                      THEN 1 END) AS sessions_72h,
           MAX(CASE WHEN ev.event_name = 'app_open' AND CAST(ev.event_ts AS DATE) = u.d0 + CAST($day AS INTEGER)
                    THEN 1 ELSE 0 END) AS d30,
           MAX(CASE WHEN ev.event_name = 'app_open' AND CAST(ev.event_ts AS DATE) BETWEEN u.d0 + 28 AND u.d0 + 34
                    THEN 1 ELSE 0 END) AS w4
    FROM u JOIN events ev ON ev.user_id = u.user_id GROUP BY u.user_id
),
d AS (
    SELECT u.user_id, 1 AS deposit_72h FROM u
    JOIN transactions t ON t.user_id = u.user_id AND t.tx_type = 'deposit' AND t.status = 'success'
     AND t.tx_ts < u.t0 + to_hours(CAST($h AS INTEGER))
    GROUP BY u.user_id
)
SELECT u.user_id, u.d0, u.channel, u.country_tier, u.device_os, u.signup_method,
       COALESCE(d.deposit_72h, 0) AS deposit_72h, e.bio_72h, e.backup_72h, e.sessions_72h, e.d30, e.w4
FROM u JOIN e USING (user_id) LEFT JOIN d USING (user_id)
ORDER BY u.user_id
"""
CONTROLS = "C(channel) + C(country_tier) + C(device_os) + C(signup_method) + C(cohort_week)"
MODELS = {   # 名字 → (公式, 中文说明)
    "naive": ("d30 ~ aha", "不控制任何变量（= 直接对比）"),
    "adjusted_pre": (f"d30 ~ aha + {CONTROLS}", "控制渠道/地区/系统/注册方式/注册周"),
    "adjusted": (f"d30 ~ aha + {CONTROLS} + np.log1p(sessions_72h)", "再加早期投入度代理：72 小时内打开次数"),
}


def activation_dataset(con, window_hours=ACTIVATION_WINDOW_HOURS, outcome_day=ACTIVATION_OUTCOME_DAY):
    """每个注册用户一行：72 小时内三件事做没做、aha（三件都做）、D30、W4、控制变量。"""
    cutoff = last_day(con) - pd.Timedelta(days=34)        # W4 的最后一天（第 34 天）也要能看到
    df = con.execute(AHA_SQL, {"cutoff": str(cutoff.date()), "h": int(window_hours),
                               "day": int(outcome_day)}).df()
    df["aha"] = (df["deposit_72h"] & df["bio_72h"] & df["backup_72h"]).astype(int)
    df["cohort_week"] = pd.to_datetime(df["d0"]).dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")
    return df


def combo_table(df, outcome="d30"):
    """8 种组合（首充/生物识别/恢复备份 各做没做）的人数和留存率，带 95% CI（正态近似）。"""
    g = df.groupby(["deposit_72h", "bio_72h", "backup_72h"])[outcome].agg(["size", "mean"]).reset_index()
    g.columns = ["deposit_72h", "bio_72h", "backup_72h", "n_users", "retention"]
    se = np.sqrt(g["retention"] * (1 - g["retention"]) / g["n_users"])
    g["ci_low"], g["ci_high"] = g["retention"] - 1.96 * se, g["retention"] + 1.96 * se
    g["n_actions"] = g[["deposit_72h", "bio_72h", "backup_72h"]].sum(axis=1)
    names = {"deposit_72h": "首充", "bio_72h": "生物识别", "backup_72h": "恢复备份"}
    g["combo"] = g.apply(lambda r: " + ".join(v for k, v in names.items() if r[k]) or "一件都没做", axis=1)
    g["share_of_users"] = g["n_users"] / g["n_users"].sum()
    return g.sort_values("retention", ascending=False).reset_index(drop=True)


def _att_pp(model, df):
    """g-computation：只看 aha 组，分别假设"做了 / 没做"去预测，平均差值 = ATT（pp）。"""
    treated = df[df["aha"] == 1]
    return 100 * float((model.predict(treated.assign(aha=1)) - model.predict(treated.assign(aha=0))).mean())


def aha_estimates(df):
    """三个模型的几率比（OR）、95% CI 和 ATT（pp）。naive 模型的 ATT 恰好等于直接对比的差距。"""
    rows = []
    for name, (formula, desc) in MODELS.items():
        m = smf.logit(formula, data=df).fit(disp=0, maxiter=200)
        lo, hi = m.conf_int().loc["aha"]
        rows.append({"model": name, "description": desc, "odds_ratio": float(np.exp(m.params["aha"])),
                     "or_ci_low": float(np.exp(lo)), "or_ci_high": float(np.exp(hi)),
                     "p_value": float(m.pvalues["aha"]), "att_pp": _att_pp(m, df)})
    out = pd.DataFrame(rows)
    out["aha_rate"] = df["aha"].mean()
    out["d30_aha"] = df.loc[df["aha"] == 1, "d30"].mean()
    out["d30_non_aha"] = df.loc[df["aha"] == 0, "d30"].mean()
    return out


def encouragement_design(base_d30, new_users_per_day, uptake_lifts=(0.10, 0.20),
                         causal_effects_pp=(5.0, 10.0, 20.0), alpha=0.05, power=0.80):
    """验证因果的实验设计：随机给一半新用户"新手引导激励"（例如首充免 gas + 完成清单提示）。

    不能强迫用户完成 aha，只能"鼓励"→ 实验组的 aha 完成率只会提高 uptake_lift。
    整体可观测到的效应（ITT）≈ uptake_lift × aha 的真实因果效应，所以 ITT 很小，需要的样本很大。
    返回：每种假设下 ITT、每组需要的人数、按当前日新增要跑多少天。
    """
    rows = []
    for lift in uptake_lifts:
        for eff in causal_effects_pp:
            itt = lift * eff / 100
            n = XS.sample_size_two_prop(base_d30, base_d30 + itt, alpha, power)
            rows.append({"uptake_lift_pp": 100 * lift, "assumed_causal_effect_pp": eff, "itt_pp": 100 * itt,
                         "n_per_arm": n, "days_needed": int(np.ceil(2 * n / new_users_per_day))})
    return pd.DataFrame(rows)
