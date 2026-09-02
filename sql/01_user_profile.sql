-- ============================================================
-- 01 用户画像速览：每个渠道带来多少人、多少人真正完成注册
-- ------------------------------------------------------------
-- 业务问题：
--   各获客渠道分别有多少人"开始注册"？其中多少人完成了注册？平均获客成本多少？
--   （增长分析的第一步永远是先看清"人从哪里来"。）
-- SQL 知识点（入门）：
--   SELECT / FROM / WHERE / GROUP BY / HAVING / ORDER BY、COUNT、SUM、AVG、
--   CASE WHEN、ROUND、给列起别名（AS）。
-- 结果怎么读：
--   一行一个渠道。signup_completion_rate = 完成注册人数 / 开始注册人数。
--   avg_cost_per_started_usd 是"每个开始注册的人"的平均获客成本，
--   organic（自然流量）没有买量成本，所以是 0。
--   注意：users 表里包含"开始注册但放弃"的人，is_registered = TRUE 才是真正的注册用户。
-- ============================================================
SELECT
    channel,                                                     -- 按渠道分组
    COUNT(*)                                        AS started_signups,   -- 每个渠道开始注册的人数
    CAST(SUM(CASE WHEN is_registered THEN 1 ELSE 0 END) AS BIGINT)
                                                    AS registered_users, -- 条件计数：只数完成注册的
    ROUND(AVG(CASE WHEN is_registered THEN 1.0 ELSE 0.0 END), 4)
                                                    AS signup_completion_rate,
    ROUND(AVG(acquisition_cost_usd), 3)             AS avg_cost_per_started_usd
FROM users
WHERE register_ts >= TIMESTAMP '2026-01-01'                     -- WHERE：先过滤行（这里只是演示写法）
GROUP BY channel                                                -- GROUP BY：每个渠道压成一行
HAVING COUNT(*) >= 100                                          -- HAVING：过滤"分组之后"的结果（样本太小的渠道不看）
ORDER BY started_signups DESC, channel;                         -- 排序时加第二个键，保证结果每次顺序一致
