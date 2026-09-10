-- ============================================================
-- 12 每个用户的第 N 笔交易（经典题型：ROW_NUMBER 取"每组第 N 个"）
-- ------------------------------------------------------------
-- 业务问题：
--   用户的第 1、2、3……笔交易分别是什么类型、多大金额、和上一笔隔了多久？
--   从第 1 笔走到第 2 笔、第 3 笔的人还剩多少？（交易习惯是怎么养成的、在哪一笔掉人最多。）
-- SQL 知识点（常见要点）：
--   ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY tx_ts, tx_id)：给每个用户的交易按时间编号 1,2,3…；
--   想取"每个用户第 3 笔"就在外层 WHERE tx_seq = 3（窗口函数不能直接写进 WHERE，所以要先用 CTE 算出来）；
--   LAG() 取上一笔的时间算间隔；ORDER BY 里加 tx_id 作为决胜键，防止同一秒的两笔顺序不确定。
-- 结果怎么读：
--   每行 = 全体用户的"第 N 笔成功交易"（N = 1..10）。users = 至少做到第 N 笔的人数；
--   pct_of_first = users / 第 1 笔人数（逐笔衰减曲线）；median_gap_hours = 距上一笔的中位小时数；
--   share_deposit / share_swap / share_bridge = 该笔是充值 / 兑换 / 跨链的占比（第 1 笔几乎都是充值，
--   后面逐渐出现产生手续费的兑换和跨链）。只统计用户主动发起的成功交易（不含后台 earn_redeem）。
-- ============================================================
WITH ordered AS (             -- 给每个用户的成功交易编号，并取上一笔时间
    SELECT user_id, tx_id, tx_ts, tx_type, amount_usd,
           ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY tx_ts, tx_id) AS tx_seq,
           LAG(tx_ts)   OVER (PARTITION BY user_id ORDER BY tx_ts, tx_id) AS prev_ts
    FROM transactions
    WHERE status = 'success' AND tx_type <> 'earn_redeem'
),
first_n AS (                  -- 只留前 10 笔
    SELECT *, DATE_DIFF('second', prev_ts, tx_ts) / 3600.0 AS gap_hours   -- 用秒再换算：DATE_DIFF('minute') 数的是分钟边界个数，不是真实经过的分钟；DATE_DIFF 为 DuckDB/MySQL 风格
    FROM ordered
    WHERE tx_seq <= 10
)
SELECT
    tx_seq,
    COUNT(*)                                                         AS users,
    ROUND(COUNT(*) * 1.0 / FIRST_VALUE(COUNT(*)) OVER (ORDER BY tx_seq), 4) AS pct_of_first,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY gap_hours), 2) AS median_gap_hours,
    ROUND(AVG(amount_usd), 2)                                        AS avg_amount_usd,
    ROUND(AVG(CASE WHEN tx_type = 'deposit' THEN 1.0 ELSE 0.0 END), 4) AS share_deposit,
    ROUND(AVG(CASE WHEN tx_type = 'swap'    THEN 1.0 ELSE 0.0 END), 4) AS share_swap,
    ROUND(AVG(CASE WHEN tx_type = 'bridge'  THEN 1.0 ELSE 0.0 END), 4) AS share_bridge
FROM first_n
GROUP BY tx_seq
ORDER BY tx_seq;
