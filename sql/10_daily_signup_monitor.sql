-- ============================================================
-- 10 版本监控告警：每天、每个「系统 × 注册方式」的验证码失败率与注册完成率
-- ------------------------------------------------------------
-- 业务问题：
--   09 告诉我们"哪个格子出了问题"，但线上我们希望**第一天就发现**，而不是月底复盘才发现。
--   怎么做一个简单的每日监控：当天指标明显低于"过去两周自己的水平"就报警？
-- SQL 知识点：
--   窗口函数的"帧"：AVG() OVER (PARTITION BY 分组 ORDER BY 日期 ROWS BETWEEN 42 PRECEDING AND 14 PRECEDING)
--   = 这个分组里"14 天前到 42 天前"这 29 天的平均（跳过最近 13 天）；用它做基线，今天 vs 基线 = 告警规则。
--   为什么基线必须跳过最近一段时间：如果基线包含"刚刚发生的天"，一场持续 10 天的事故会把基线自己一路拉低，
--   告警逐天变迟钝甚至消失（我们第一版用"过去 14 天滚动平均"就是这样漏报的）。基线应该代表"正常时期的水平"，
--   所以要把"可能正在出事的最近两周"排除在外；代价是基线对真实的长期趋势反应慢一点。
-- 结果怎么读：
--   按"开始注册当天（UTC）"统计：started = 开始注册人数；otp_fail_rate = 验证码发送失败次数 / 验证码发送次数；
--   completion_rate = 完成注册 / 开始注册；baseline_completion = 滞后基线：14–42 天前（共 29 天）的日均完成率，不含最近两周，避免事故把基线拉低。
--   alert = TRUE 表示：当天 started ≥ 50、基线至少有 14 天数据，且完成率比基线低 15pp 以上（样本太小或阈值太低会误报）。
--   在 Android / phone 这一组里，事故窗口（2026-04-08 至 04-18，共 11 天）内的告警集中出现，
--   具体哪几天触发、哪天恢复见本文件对应的 CSV（outputs/tables/sql_10_daily_signup_monitor.csv）；
--   其他三组应基本没有告警。已知局限：事故结束后的约两周里，基线窗口仍会包含事故天，基线略低，所以恢复期不会误报但也更不敏感。
-- ============================================================
WITH signup AS (              -- 每个"开始注册"的人：日期、分组、是否完成、验证码发送/失败次数
    SELECT u.user_id,
           CAST(u.register_ts AS DATE)             AS signup_date,
           u.device_os || ' / ' || u.signup_method AS segment,   -- || 是标准 SQL 的字符串拼接
           u.is_registered
    FROM users u
),
otp AS (
    SELECT user_id,
           COUNT(*)                                                AS otp_sent,
           SUM(CASE WHEN error_code IS NOT NULL THEN 1 ELSE 0 END) AS otp_failed
    FROM events
    WHERE event_name = 'otp_sent'
    GROUP BY user_id
),
daily AS (
    SELECT s.signup_date, s.segment,
           COUNT(*)                                          AS started,
           AVG(CASE WHEN s.is_registered THEN 1.0 ELSE 0.0 END) AS completion_rate,
           SUM(COALESCE(o.otp_failed, 0)) * 1.0 / NULLIF(SUM(COALESCE(o.otp_sent, 0)), 0) AS otp_fail_rate
    FROM signup s
    LEFT JOIN otp o ON o.user_id = s.user_id
    GROUP BY s.signup_date, s.segment
),
with_baseline AS (
    SELECT *,
           AVG(completion_rate) OVER (PARTITION BY segment ORDER BY signup_date
                                      ROWS BETWEEN 42 PRECEDING AND 14 PRECEDING) AS baseline_completion,
           COUNT(*) OVER (PARTITION BY segment ORDER BY signup_date
                          ROWS BETWEEN 42 PRECEDING AND 14 PRECEDING) AS baseline_days
    FROM daily
)
SELECT
    signup_date, segment, started,
    ROUND(otp_fail_rate, 4)         AS otp_fail_rate,
    ROUND(completion_rate, 4)       AS completion_rate,
    ROUND(baseline_completion, 4)   AS baseline_completion,
    COALESCE(started >= 50 AND baseline_days >= 14 AND completion_rate < baseline_completion - 0.15, FALSE) AS alert
FROM with_baseline
ORDER BY signup_date, segment;
