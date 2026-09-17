"""渠道质量与预算重分配（GT3）：每花 1 美元买量，90 天内收回多少？钱应该从哪挪到哪？

背景：市场团队按"获客成本（CAC）最低"评估渠道，空投（airdrop）看起来最划算。
但便宜的用户可能不留存、不充值、不交易。要同时看：
- 回报：LTV/CAC，LTV 用"注册后 90 天的人均净手续费"（fee_usd − coupon_discount_usd）做代理；
- 质量：D30 留存、30 天人均净充值、"快进快出"（充了就提走）和"一次性用户"的比例——羊毛用户的典型痕迹。

口径要点（常见坑）：
1. 右删失：90 天窗口要完整可见。D0 + 89 天 ≤ 数据截止日的 cohort 才算（本数据是 04-02 及以前注册的人），
   更晚注册的人只观察了一部分，算进来会低估 LTV。CAC 也只用同一批 cohort，分子分母同口径；
2. CAC = 买量总成本（含注册中途放弃的人）÷ 完成注册人数；organic 没有买量成本（CAC=0），不算比值；
3. 这是"平均"回报，不是"边际"回报：再多投 1 美元，回报通常更低（好的流量先被买完）——预算建议要打折扣。
"""
import numpy as np
import pandas as pd

from config import LTV_WINDOW_DAYS, SIM_START
from src.analysis.data_access import last_day

LTV_SQL = """
WITH c AS (   -- 观察期完整的 cohort：开始注册日 ≤ cutoff（注册流程都在同一天完成）
    SELECT u.user_id, u.channel, u.is_registered, u.acquisition_cost_usd,
           CAST(u.register_complete_ts AS DATE) AS d0
    FROM users u WHERE CAST(u.register_ts AS DATE) <= CAST($cutoff AS DATE)
),
money AS (    -- 注册后第 0 ~ w−1 天的成功交易
    SELECT c.user_id,
           SUM(t.fee_usd - t.coupon_discount_usd) AS net_fee,
           SUM(CASE WHEN t.tx_type = 'deposit' THEN t.amount_usd
                    WHEN t.tx_type = 'withdraw' THEN -t.amount_usd ELSE 0 END) AS net_deposit
    FROM c JOIN transactions t ON t.user_id = c.user_id AND t.status = 'success'
     AND CAST(t.tx_ts AS DATE) - c.d0 < CAST($w AS INTEGER)
    GROUP BY c.user_id
),
d30 AS (SELECT DISTINCT c.user_id FROM c JOIN events e ON e.user_id = c.user_id
        AND e.event_name = 'app_open' AND CAST(e.event_ts AS DATE) = c.d0 + 30)
SELECT c.channel,
       COUNT(*)                                          AS started,
       SUM(CASE WHEN c.is_registered THEN 1 ELSE 0 END)  AS registered,
       SUM(c.acquisition_cost_usd)                       AS spend_usd,
       SUM(COALESCE(m.net_fee, 0))                       AS net_fee_usd,
       SUM(COALESCE(m.net_deposit, 0))                   AS net_deposit_usd,
       COUNT(d30.user_id)                                AS d30_users
FROM c LEFT JOIN money m USING (user_id) LEFT JOIN d30 USING (user_id)
GROUP BY c.channel ORDER BY c.channel
"""

QUALITY_SQL = """
WITH c AS (SELECT user_id, channel, CAST(register_complete_ts AS DATE) AS d0 FROM users
           WHERE is_registered AND CAST(register_complete_ts AS DATE) <= CAST($cutoff AS DATE)),
m AS (SELECT c.user_id,
             SUM(CASE WHEN t.tx_type = 'deposit' THEN t.amount_usd ELSE 0 END)  AS dep,
             SUM(CASE WHEN t.tx_type = 'withdraw' THEN t.amount_usd ELSE 0 END) AS wd
      FROM c JOIN transactions t ON t.user_id = c.user_id AND t.status = 'success'
       AND CAST(t.tx_ts AS DATE) - c.d0 < 30 GROUP BY c.user_id),
late AS (SELECT DISTINCT c.user_id FROM c JOIN events e ON e.user_id = c.user_id
         AND e.event_name = 'app_open' AND CAST(e.event_ts AS DATE) - c.d0 BETWEEN 8 AND 29)
SELECT c.channel, COUNT(*) AS registered,
       AVG(CASE WHEN m.dep > 0 THEN 1.0 ELSE 0.0 END)                         AS deposit_rate_30d,
       AVG(CASE WHEN m.dep > 0 THEN (m.wd >= 0.8 * m.dep)::INT END)           AS quick_cashout_share,
       AVG(CASE WHEN late.user_id IS NULL THEN 1.0 ELSE 0.0 END)              AS gone_after_d7_share
FROM c LEFT JOIN m USING (user_id) LEFT JOIN late USING (user_id)
GROUP BY c.channel ORDER BY c.channel
"""


def full_window_cutoff(con, window_days):
    """窗口完整可见的最晚 D0：D0 + (window_days − 1) ≤ 数据截止日。"""
    return last_day(con) - pd.Timedelta(days=window_days - 1)


def channel_ltv_cac(con, window_days=LTV_WINDOW_DAYS):
    """每个渠道（只含窗口完整的 cohort）：CAC、窗口内人均净手续费（LTV 代理）、LTV/CAC、D30、人均净充值。"""
    cutoff = full_window_cutoff(con, window_days)
    df = con.execute(LTV_SQL, {"cutoff": str(cutoff.date()), "w": int(window_days)}).df()
    df[["started", "registered", "d30_users"]] = df[["started", "registered", "d30_users"]].astype("int64")
    df["cohort_cutoff"] = cutoff.strftime("%Y-%m-%d")
    df["window_days"] = window_days
    df["cac_per_registered_usd"] = df["spend_usd"] / df["registered"]
    df["ltv_per_registered_usd"] = df["net_fee_usd"] / df["registered"]
    df["ltv_to_cac"] = (df["ltv_per_registered_usd"] / df["cac_per_registered_usd"]).where(df["spend_usd"] > 0)
    df["payback"] = np.where(df["ltv_to_cac"].isna(), "无买量成本",
                             np.where(df["ltv_to_cac"] >= 1, "窗口内回本", "窗口内未回本"))
    df["d30_retention"] = df["d30_users"] / df["registered"]
    df["net_deposit_per_registered_usd"] = df["net_deposit_usd"] / df["registered"]
    return df.sort_values("ltv_to_cac", ascending=False, na_position="last").reset_index(drop=True)


def quality_signals(con):
    """渠道的"羊毛痕迹"（注册后 30 天，只含观察满 30 天的人）：
    - quick_cashout_share：充过值的人里，30 天内提走 ≥ 80% 充值金额的比例（充了就走）；
    - gone_after_d7_share：注册后第 8–29 天一次都没打开的比例（做完新手任务就消失）。"""
    cutoff = full_window_cutoff(con, 30)
    return con.execute(QUALITY_SQL, {"cutoff": str(cutoff.date())}).df()


def budget_scenario(ltv, shift_from="paid_social", targets=("referral", "kol", "app_store_search"),
                    shift_share=0.5, efficiencies=(1.0, 0.7, 0.5)):
    """把 shift_from 渠道 shift_share 的预算，按现有投放比例挪给 targets，90 天净手续费会变多少？

    efficiency = 新增预算的边际回报 / 现在的平均回报（边际递减假设）。1.0 = 不递减（最乐观）。
    break_even_efficiency：边际回报打到这个折扣以下，挪预算就不划算了。
    金额按"每 30 天"折算：cohort 区间里总花费 / 区间天数 × 30。
    """
    t = ltv.set_index("channel")
    days = (pd.Timestamp(t["cohort_cutoff"].iloc[0]) - pd.Timestamp(SIM_START)).days + 1
    monthly = t["spend_usd"] / days * 30
    moved = shift_share * monthly[shift_from]
    weights = monthly[list(targets)] / monthly[list(targets)].sum()
    target_ratio = float((weights * t.loc[list(targets), "ltv_to_cac"]).sum())
    from_ratio = float(t.at[shift_from, "ltv_to_cac"])
    rows = []
    for e in efficiencies:
        gain = moved * (e * target_ratio - from_ratio)
        rows.append({"scenario": f"边际回报 = 平均的 {e:.0%}", "efficiency": e, "moved_budget_per_30d_usd": moved,
                     "from_ltv_to_cac": from_ratio, "target_ltv_to_cac_weighted": target_ratio,
                     "net_fee_90d_change_per_30d_budget_usd": gain})
    out = pd.DataFrame(rows)
    out["break_even_efficiency"] = from_ratio / target_ratio
    return out
