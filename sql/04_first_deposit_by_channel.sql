-- ============================================================
-- 04 注册 → 首充：各渠道多少人充了值、多久充的
-- ------------------------------------------------------------
-- 业务问题：
--   注册只是开始，"首充"（第一笔成功充值）才是钱包用户真正产生价值的第一步。
--   各渠道注册用户里多少人首充了？多快？首充金额多大？
-- SQL 知识点：
--   JOIN（users 和"每人首充"那张小表按 user_id 连接）、MIN() 取最早时间、
--   LEFT JOIN 保留没首充的人、CASE 做分桶、PERCENTILE_CONT 求中位数。
-- 结果怎么读：
--   deposit_conversion = 首充人数 / 注册人数（只含完成注册的人）。
--   median_days_to_first_deposit 是首充者的"从注册到首充"中位天数（0 = 当天）。
--   convert_within_7d = 注册后 7 天内首充的比例；只统计注册满 7 天的用户，
--   避免最近注册的人"还没来得及"被误算成没转化。
-- ============================================================
WITH data_end AS (            -- 数据截止日：用来判断某个用户是否"观察满 7 天"
    SELECT MAX(CAST(event_ts AS DATE)) AS last_day FROM events
),
first_deposit AS (            -- 每个用户的第一笔成功充值（GROUP BY + MIN 的经典用法）
    SELECT user_id,
           MIN(tx_ts) AS first_deposit_ts
    FROM transactions
    WHERE tx_type = 'deposit' AND status = 'success'
    GROUP BY user_id
),
reg AS (                      -- 注册用户 + 是否首充 + 注册到首充隔了几天
    SELECT u.user_id,
           u.channel,
           f.user_id IS NOT NULL                       AS has_deposit,
           CAST(f.first_deposit_ts AS DATE) - CAST(u.register_complete_ts AS DATE) AS days_to_deposit,
           CAST(u.register_complete_ts AS DATE) + 7 <= d.last_day                  AS observed_7d
    FROM users u
    LEFT JOIN first_deposit f ON f.user_id = u.user_id
    CROSS JOIN data_end d
    WHERE u.is_registered
)
SELECT
    channel,
    COUNT(*)                                                       AS registered_users,
    CAST(SUM(CASE WHEN has_deposit THEN 1 ELSE 0 END) AS BIGINT)  AS depositors,
    ROUND(AVG(CASE WHEN has_deposit THEN 1.0 ELSE 0.0 END), 4)     AS deposit_conversion,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY days_to_deposit), 1) AS median_days_to_first_deposit,
    ROUND(AVG(CASE WHEN observed_7d THEN
                   CASE WHEN has_deposit AND days_to_deposit <= 7 THEN 1.0 ELSE 0.0 END
              END), 4)                                             AS convert_within_7d
FROM reg
GROUP BY channel
ORDER BY registered_users DESC, channel;
