"""渠道 LTV 的"按月拆开"：每个月有多少人还在用、每个在用的人贡献多少净手续费。

背景：
    notebook 02 给出的是"注册后 90 天人均净手续费 ÷ CAC"（LTV90/CAC）一个总数。
    财务和市场更常问的是："多久回本？" "再往后看 12 个月呢？" 要回答这两个问题，就要把 90 天拆成 3 个月：
        第 m 个月的人均净手续费 = 第 m 个月活跃率 × 第 m 个月每个活跃用户的净手续费
    这样 Excel 回本模型（excel/增长模型.xlsx）可以用"留存曲线 × 每活跃用户收入"往后外推，
    而前 3 个月加起来正好等于 notebook 02 的 LTV90（同一批 cohort、同一个净手续费口径），可以交叉核对。

口径（与 src/analysis/channel_quality.py 完全相同，才能核对）：
    - cohort：开始注册日 ≤ 90 天窗口完整可见的最晚日期（本数据是 04-02），分母 = 完成注册的人；
    - 第 m 个月 = 注册完成后第 30(m−1) ~ 30m−1 天（第 1 个月含注册当天，所以第 1 个月活跃率接近 100%）；
    - 活跃 = 这个月里至少有一次 app_open；净手续费 = fee_usd − coupon_discount_usd，只算成功交易。
"""
import pandas as pd

from config import LTV_WINDOW_DAYS
from src.analysis.channel_quality import full_window_cutoff

MONTH_DAYS = 30                                    # "一个月"按 30 天算：90 天窗口正好 3 个月
N_MONTHS = LTV_WINDOW_DAYS // MONTH_DAYS

MONTHLY_SQL = """
WITH c AS (
    SELECT user_id, channel, CAST(register_complete_ts AS DATE) AS d0
    FROM users WHERE is_registered AND CAST(register_ts AS DATE) <= CAST($cutoff AS DATE)
),
months AS (SELECT UNNEST(RANGE(1, CAST($n AS INTEGER) + 1)) AS month),
active AS (   -- 第 m 个月里打开过 App 的人（每人每月只算一次）
    SELECT DISTINCT c.user_id, CAST(FLOOR((CAST(e.event_ts AS DATE) - c.d0) / $d) AS INTEGER) + 1 AS month
    FROM c JOIN events e ON e.user_id = c.user_id AND e.event_name = 'app_open'
     AND CAST(e.event_ts AS DATE) - c.d0 BETWEEN 0 AND $d * $n - 1
),
fee AS (      -- 第 m 个月的成功交易净手续费
    SELECT c.user_id, CAST(FLOOR((CAST(t.tx_ts AS DATE) - c.d0) / $d) AS INTEGER) + 1 AS month,
           SUM(t.fee_usd - t.coupon_discount_usd) AS net_fee
    FROM c JOIN transactions t ON t.user_id = c.user_id AND t.status = 'success'
     AND CAST(t.tx_ts AS DATE) - c.d0 BETWEEN 0 AND $d * $n - 1
    GROUP BY 1, 2
)
SELECT c.channel, m.month,
       COUNT(DISTINCT c.user_id)                    AS registered,
       COUNT(DISTINCT a.user_id)                    AS active_users,
       COALESCE(SUM(f.net_fee), 0)                  AS net_fee_usd
FROM c CROSS JOIN months m
LEFT JOIN active a ON a.user_id = c.user_id AND a.month = m.month
LEFT JOIN fee f ON f.user_id = c.user_id AND f.month = m.month
GROUP BY c.channel, m.month
ORDER BY c.channel, m.month
"""


def monthly_ltv_by_channel(con, window_days=LTV_WINDOW_DAYS):
    """每个渠道 × 第 1~3 个月：活跃率、每活跃用户净手续费、每注册用户净手续费。

    三个月的"每注册用户净手续费"加起来 = channel_ltv_cac_90d.csv 的 ltv_per_registered_usd（测试会核对）。
    """
    cutoff = full_window_cutoff(con, window_days)
    df = con.execute(MONTHLY_SQL, {"cutoff": str(cutoff.date()), "n": N_MONTHS, "d": MONTH_DAYS}).df()
    df[["month", "registered", "active_users"]] = df[["month", "registered", "active_users"]].astype("int64")
    df["retention"] = df["active_users"] / df["registered"]
    # 每活跃用户净手续费：分母是这个月活跃的人；没人活跃时记 0（不会出现，但避免除以 0）
    df["net_fee_per_active_usd"] = (df["net_fee_usd"] / df["active_users"].where(df["active_users"] > 0)).fillna(0.0)
    df["net_fee_per_registered_usd"] = df["net_fee_usd"] / df["registered"]
    df.insert(1, "cohort_cutoff", cutoff.strftime("%Y-%m-%d"))
    return df.sort_values(["channel", "month"]).reset_index(drop=True)


def check_sums_to_ltv90(monthly, ltv90):
    """前 3 个月的"每注册用户净手续费"之和，与 notebook 02 的 LTV90 的最大差（应 ≈ 0）。"""
    total = monthly.groupby("channel")["net_fee_per_registered_usd"].sum()
    ref = ltv90.set_index("channel")["ltv_per_registered_usd"]
    return float((total.reindex(ref.index) - ref).abs().max())


if __name__ == "__main__":
    from src.analysis.data_access import connect

    with connect() as con:
        print(pd.DataFrame(monthly_ltv_by_channel(con)).to_string())
