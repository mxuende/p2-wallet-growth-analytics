-- ============================================================
-- 03 北极星指标：周活跃交易用户 WATU（对照 WAU）
-- ------------------------------------------------------------
-- 业务问题：
--   钱包产品"真正在用"的人每周有多少？只是打开看看（WAU）和真的发生交易（WATU）差多少？
--   WATU 是本项目选定的北极星指标，理由见 docs/metrics_dictionary.md。
-- SQL 知识点：
--   DATE_TRUNC('week', 日期)（把日期归到所在周的周一；DuckDB/PostgreSQL 都支持）；
--   两个 CTE 各算一个指标再用周起始日 JOIN；除法前用 NULLIF 防止除以 0。
-- 结果怎么读：
--   wau = 本周至少打开过一次 App 的人数；watu = 本周至少完成一笔成功资金操作的人数。
--   watu_to_wau = watu / wau，越高说明"来了就做事"的比例越高。
--   is_full_week = FALSE 的是首尾不满 7 天的周（2026-01-01 是周四，2026-06-30 是周二），
--   它们的人数天然偏低，画趋势图时不要把它当成"下跌"。
-- ============================================================
WITH weekly_active AS (
    SELECT DATE_TRUNC('week', CAST(event_ts AS DATE)) AS week_start,
           COUNT(DISTINCT user_id)                    AS wau,
           COUNT(DISTINCT CAST(event_ts AS DATE))     AS days_in_data
    FROM events
    WHERE event_name = 'app_open'
    GROUP BY 1
),
weekly_tx AS (
    SELECT DATE_TRUNC('week', CAST(tx_ts AS DATE)) AS week_start,
           COUNT(DISTINCT user_id)                 AS watu,
           SUM(CASE WHEN tx_type = 'deposit'  THEN amount_usd
                    WHEN tx_type = 'withdraw' THEN -amount_usd ELSE 0 END) AS net_deposit_usd,
           SUM(fee_usd - coupon_discount_usd)      AS net_fee_revenue_usd
    FROM transactions
    WHERE status = 'success' AND tx_type <> 'earn_redeem'   -- earn_redeem 是后台自动赎回，不是用户主动交易
    GROUP BY 1
)
SELECT
    CAST(a.week_start AS DATE)                              AS week_start,
    a.days_in_data = 7                                      AS is_full_week,
    a.wau,
    t.watu,
    ROUND(t.watu * 1.0 / NULLIF(a.wau, 0), 4)               AS watu_to_wau,
    ROUND(t.net_deposit_usd, 2)                             AS net_deposit_usd,
    ROUND(t.net_fee_revenue_usd, 2)                         AS net_fee_revenue_usd,
    ROUND(t.net_fee_revenue_usd / NULLIF(t.watu, 0), 3)     AS net_fee_per_watu_usd
FROM weekly_active a
JOIN weekly_tx t ON t.week_start = a.week_start
ORDER BY week_start;
