-- ============================================================
-- 15 漏斗各步的耗时：从上一步走到下一步，中位数要多久？
-- ------------------------------------------------------------
-- 业务问题：
--   漏斗不只看"多少人过了"，还要看"多快过的"。验证码一步如果中位数从 1 分钟涨到 10 分钟，
--   即使最终转化率没变，体验也已经变差了；首充要等几小时还是几天，决定了该在什么时间点推送提醒。
-- SQL 知识点：
--   沿用 14 的"严格按顺序 + 7 天时间窗"链式 CTE（本文件自带一份，保持每个文件可以独立运行）；
--   DATE_DIFF('second', 起点, 终点) 算时间差（DuckDB/MySQL 风格；PostgreSQL 用 EXTRACT(EPOCH FROM 终点-起点)）；
--   PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ...) 求中位数、0.9 求 P90 —— 耗时分布右偏，
--   用平均数会被少数"拖了几天才首充"的人拉高，所以看中位数和分位数。
-- 结果怎么读：
--   每行是相邻两步（from_step → to_step），只统计两步都到达的用户；
--   median_minutes / p90_minutes = 耗时的中位数 / 90 分位（单位：分钟）；median_hours 是中位数换算成小时。
--   "完成注册 → 建钱包"通常是系统自动完成的，耗时极短；"建钱包 → 首充"是人决定的，耗时跨度大。
-- ============================================================
WITH s1 AS (                  -- 第 1 步：开始注册（每个 users 行一个人）
    -- 只纳入"7 天窗口已完整观察到"的人：窗口超出数据截止时刻的用户（右删失）后几步天然偏低，会让转化率被低估
    SELECT user_id, register_ts AS t1 FROM users
    WHERE register_ts + INTERVAL 7 DAY <= (SELECT MAX(event_ts) FROM events)
),
s2 AS (                       -- 第 2 步：验证码验证通过（晚于 t1，且在 t1 之后 7 天内）
    SELECT s.user_id, s.t1, MIN(e.event_ts) AS t2
    FROM s1 s
    LEFT JOIN events e ON e.user_id = s.user_id AND e.event_name = 'otp_verified'
                      AND e.event_ts > s.t1 AND e.event_ts <= s.t1 + INTERVAL 7 DAY
    GROUP BY s.user_id, s.t1
),
s3 AS (                       -- 第 3 步：完成注册（晚于 t2）
    SELECT s.user_id, s.t1, s.t2, MIN(e.event_ts) AS t3
    FROM s2 s
    LEFT JOIN events e ON e.user_id = s.user_id AND e.event_name = 'register_complete'
                      AND e.event_ts > s.t2 AND e.event_ts <= s.t1 + INTERVAL 7 DAY
    GROUP BY s.user_id, s.t1, s.t2
),
s4 AS (                       -- 第 4 步：创建钱包（晚于 t3）
    SELECT s.user_id, s.t1, s.t2, s.t3, MIN(e.event_ts) AS t4
    FROM s3 s
    LEFT JOIN events e ON e.user_id = s.user_id AND e.event_name = 'wallet_created'
                      AND e.event_ts > s.t3 AND e.event_ts <= s.t1 + INTERVAL 7 DAY
    GROUP BY s.user_id, s.t1, s.t2, s.t3
),
s5 AS (                       -- 第 5 步：首充（晚于 t4 的成功充值；这里来自 transactions 表）
    SELECT s.user_id, s.t1, s.t2, s.t3, s.t4, MIN(t.tx_ts) AS t5
    FROM s4 s
    LEFT JOIN transactions t ON t.user_id = s.user_id AND t.tx_type = 'deposit' AND t.status = 'success'
                            AND t.tx_ts > s.t4 AND t.tx_ts <= s.t1 + INTERVAL 7 DAY
    GROUP BY s.user_id, s.t1, s.t2, s.t3, s.t4
),
s6 AS (                       -- 第 6 步：首笔交易（晚于 t5 的成功兑换/跨链/转出/理财申购）
    SELECT s.user_id, s.t1, s.t2, s.t3, s.t4, s.t5, MIN(t.tx_ts) AS t6
    FROM s5 s
    LEFT JOIN transactions t ON t.user_id = s.user_id AND t.status = 'success'
                            AND t.tx_type IN ('swap', 'bridge', 'transfer_out', 'earn_subscribe')
                            AND t.tx_ts > s.t5 AND t.tx_ts <= s.t1 + INTERVAL 7 DAY
    GROUP BY s.user_id, s.t1, s.t2, s.t3, s.t4, s.t5
),
pairs AS (                    -- 每个相邻步骤对的耗时（秒），只保留两步都到达的人
    SELECT 1 AS pair_no, 'register_start'  AS from_step, 'otp_verified'     AS to_step, DATE_DIFF('second', t1, t2) AS secs FROM s6 WHERE t2 IS NOT NULL UNION ALL
    SELECT 2, 'otp_verified',     'register_complete', DATE_DIFF('second', t2, t3) FROM s6 WHERE t3 IS NOT NULL UNION ALL
    SELECT 3, 'register_complete','wallet_created',    DATE_DIFF('second', t3, t4) FROM s6 WHERE t4 IS NOT NULL UNION ALL
    SELECT 4, 'wallet_created',   'first_deposit',     DATE_DIFF('second', t4, t5) FROM s6 WHERE t5 IS NOT NULL UNION ALL
    SELECT 5, 'first_deposit',    'first_trade',       DATE_DIFF('second', t5, t6) FROM s6 WHERE t6 IS NOT NULL
)
SELECT
    from_step,
    to_step,
    COUNT(*)                                                           AS users,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY secs) / 60.0, 2) AS median_minutes,
    ROUND(PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY secs) / 60.0, 2) AS p90_minutes,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY secs) / 3600.0, 2) AS median_hours
FROM pairs
GROUP BY pair_no, from_step, to_step
ORDER BY pair_no;
