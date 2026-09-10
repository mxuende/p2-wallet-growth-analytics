-- ============================================================
-- 14 激活漏斗（严格按顺序 + 时间窗）：开始注册 → 验证 → 完成注册 → 建钱包 → 首充 → 首笔交易
-- ------------------------------------------------------------
-- 业务问题：
--   新用户从"点开注册"走到"真正用上产品"的每一步，各有多少人？在哪一步流失最多？
-- SQL 知识点（常见要点：漏斗题）：
--   "严格按顺序"的写法：后一步必须发生在"前一步的时间之后"，并且在时间窗内（这里 = 开始注册后 7 天内）。
--   做法是链式 CTE：s2 从 s1 出发找"晚于 t1 的最早 otp_verified"，s3 从 s2 出发找"晚于 t2 的最早 register_complete"……
--   每一步都 LEFT JOIN 上一步，上一步缺失（NULL）时后面自然全是 NULL，不会出现"没验证就完成注册"的错位。
--   为什么不能只用"这个用户有没有发生过某事件"：那样会把顺序颠倒、超出时间窗的人也算进去，转化率虚高。
--   最后用 UNION ALL 把一行多列"竖起来"成多行，再用 LAG() 算相邻两步的转化率。
-- 结果怎么读：
--   users = 到达该步的人数；pct_of_step1 = 相对第 1 步的整体转化；step_conversion = 相对上一步的转化率；
--   dropoff = 上一步到这一步流失的人数。
--   第 1 步是 users 表里"开始注册且 7 天窗口已观察满的人"（注册时间早于数据截止前 7 天，避免右删失），包含放弃注册的人（故意的：漏斗要看到注册环节本身的损耗）；
--   第 3 步之后才是真正的注册用户。"首笔交易"= 首充之后的第一笔成功的兑换/跨链/转出/理财申购（用户主动使用产品功能）。
--   注意口径坑：漏斗的"注册"用 register_complete（完成），不是 register_start（开始）。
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
counts AS (                   -- COUNT(列) 只数非空 → 每一步的到达人数
    SELECT COUNT(t1) AS c1, COUNT(t2) AS c2, COUNT(t3) AS c3,
           COUNT(t4) AS c4, COUNT(t5) AS c5, COUNT(t6) AS c6
    FROM s6
),
long_form AS (                -- 一行多列 → 多行（竖起来），方便用 LAG 比较相邻两步
    SELECT 1 AS step_no, 'register_start'    AS step_name, c1 AS users FROM counts UNION ALL
    SELECT 2, 'otp_verified',                c2 FROM counts UNION ALL
    SELECT 3, 'register_complete',           c3 FROM counts UNION ALL
    SELECT 4, 'wallet_created',              c4 FROM counts UNION ALL
    SELECT 5, 'first_deposit',               c5 FROM counts UNION ALL
    SELECT 6, 'first_trade',                 c6 FROM counts
)
SELECT
    step_no,
    step_name,
    users,
    ROUND(users * 1.0 / FIRST_VALUE(users) OVER (ORDER BY step_no), 4)  AS pct_of_step1,
    ROUND(users * 1.0 / LAG(users) OVER (ORDER BY step_no), 4)          AS step_conversion,
    LAG(users) OVER (ORDER BY step_no) - users                          AS dropoff
FROM long_form
ORDER BY step_no;
