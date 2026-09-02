-- ============================================================
-- 05 日趋势 + 窗口函数：同比上周、7 日均线、累计净充值
-- ------------------------------------------------------------
-- 业务问题：
--   DAU 今天比上周同一天涨了还是跌了？剔除"周末效应"后趋势如何？
--   市场暴跌那周，活跃、充值、提现分别怎么动？（用来把"市场原因"和"产品原因"分开。）
-- SQL 知识点（窗口函数）：
--   LAG / LEAD：取前 / 后几行的值；AVG() OVER (ORDER BY ... ROWS BETWEEN ...)：滑动平均；
--   SUM() OVER (ORDER BY ...)：累计求和（running total）。
--   窗口函数和 GROUP BY 的区别：GROUP BY 把多行压成一行，窗口函数保留每一行、只是"多看了周围几行"。
-- 结果怎么读：
--   dau_vs_last_week_pct = 今天 DAU 相对 7 天前同一天的变化（用同星期几比较，消除周末效应）。
--   dau_7d_avg = 当天及前 6 天的 DAU 平均；前 6 天不满时为空。
--   cum_net_deposit_usd = 从第一天累计的净充值，一路向上说明资金持续净流入。
--   crypto_index 是虚构的市场指数；它大跌的那一周 DAU 和充值同步下降、提现上升。
-- ============================================================
WITH dau AS (
    SELECT CAST(event_ts AS DATE) AS date, COUNT(DISTINCT user_id) AS dau
    FROM events
    WHERE event_name = 'app_open'
    GROUP BY 1
),
money AS (
    SELECT CAST(tx_ts AS DATE) AS date,
           SUM(CASE WHEN tx_type = 'deposit'  THEN amount_usd ELSE 0 END) AS deposit_usd,
           SUM(CASE WHEN tx_type = 'withdraw' THEN amount_usd ELSE 0 END) AS withdraw_usd
    FROM transactions
    WHERE status = 'success'
    GROUP BY 1
),
daily AS (                    -- 先拼成一张"每天一行"的底表，窗口函数都在它上面算
    SELECT d.date, d.dau,
           COALESCE(m.deposit_usd, 0)  AS deposit_usd,
           COALESCE(m.withdraw_usd, 0) AS withdraw_usd,
           x.crypto_index
    FROM dau d
    LEFT JOIN money m ON m.date = d.date
    LEFT JOIN market_index_daily x ON x.date = d.date
)
SELECT
    date,
    dau,
    LAG(dau, 7) OVER (ORDER BY date)                                    AS dau_last_week,
    ROUND(100.0 * (dau - LAG(dau, 7) OVER (ORDER BY date))
          / NULLIF(LAG(dau, 7) OVER (ORDER BY date), 0), 2)             AS dau_vs_last_week_pct,
    LEAD(dau, 1) OVER (ORDER BY date)                                   AS dau_next_day,
    CASE WHEN COUNT(*) OVER w7 = 7 THEN ROUND(AVG(dau) OVER w7, 1) END  AS dau_7d_avg,
    ROUND(deposit_usd, 2)                                               AS deposit_usd,
    ROUND(withdraw_usd, 2)                                              AS withdraw_usd,
    ROUND(SUM(deposit_usd - withdraw_usd) OVER (ORDER BY date), 2)      AS cum_net_deposit_usd,
    ROUND(withdraw_usd / NULLIF(deposit_usd, 0), 3)                     AS withdraw_to_deposit_ratio,
    crypto_index
FROM daily
WINDOW w7 AS (ORDER BY date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)   -- 命名窗口：当天 + 前 6 天
ORDER BY date;
