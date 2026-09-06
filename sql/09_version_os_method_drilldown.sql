-- ============================================================
-- 09 下钻：按「注册时 App 版本 × 系统 × 注册方式」拆注册完成率与 D1 留存
-- ------------------------------------------------------------
-- 业务问题：
--   整体 D1 留存突然掉了，是哪一类用户出的问题？这是"留存下降怎么排查"的核心一步：
--   把一个大数字按维度（版本、系统、注册方式）拆开，找到"掉得最厉害的那一格"。
-- SQL 知识点：
--   多维度 GROUP BY；LEFT JOIN 到"每人的 OTP 失败次数"小表；
--   窗口函数 AVG() OVER (PARTITION BY ...) 算"同一系统 × 注册方式"下所有版本的平均水平，
--   再用当前格子减去它——这就是"这一格比同类低多少"（异常检测的最朴素写法）。
-- 结果怎么读：
--   每行一个「版本 × 系统 × 注册方式」。started = 开始注册人数，completion_rate = 完成注册比例，
--   otp_fail_per_started = 平均每个开始注册的人遇到几次验证码失败（otp_sent 事件上 error_code 非空）。
--   d1_retention 只含完成注册且 D1 已观察满的用户。
--   d1_vs_peers_pp 与 completion_vs_peers_pp = 比"同系统同注册方式的所有版本平均"高/低多少个百分点；
--   显著为负（例如 −10pp 以上）的格子就是要深挖的对象。样本量太小（started < 200）的格子既不参与 peers 平均，也不显示偏差。
--   注意：peers 平均里包含异常格子自己，所以同组其他格子会被拉得略偏正；先找最负的那一格，再回头看别的。
--   提示：版本号是用户"注册时"的版本，所以版本事故会集中出现在某一个版本 × 某个系统 × 某种注册方式。
-- ============================================================
WITH data_end AS (SELECT MAX(CAST(event_ts AS DATE)) AS last_day FROM events),
otp_fail AS (                 -- 每个用户遇到几次验证码失败
    SELECT user_id,
           SUM(CASE WHEN error_code IS NOT NULL THEN 1 ELSE 0 END) AS n_fail
    FROM events
    WHERE event_name = 'otp_sent'
    GROUP BY user_id
),
d1 AS (                       -- 每个注册用户第二天是否回来（只留 D1 已观察满的人）
    SELECT u.user_id,
           MAX(CASE WHEN CAST(e.event_ts AS DATE) - CAST(u.register_complete_ts AS DATE) = 1 THEN 1 ELSE 0 END) AS active_d1
    FROM users u
    LEFT JOIN events e ON e.user_id = u.user_id AND e.event_name = 'app_open'
    CROSS JOIN data_end d
    WHERE u.is_registered AND CAST(u.register_complete_ts AS DATE) + 1 <= d.last_day
    GROUP BY u.user_id
),
cell AS (                     -- 每个「版本 × 系统 × 注册方式」格子的汇总
    SELECT u.app_version_at_signup AS app_version,
           u.device_os,
           u.signup_method,
           COUNT(*)                                          AS started,
           CAST(SUM(CASE WHEN u.is_registered THEN 1 ELSE 0 END) AS BIGINT) AS registered,
           AVG(CASE WHEN u.is_registered THEN 1.0 ELSE 0.0 END) AS completion_rate,
           AVG(COALESCE(o.n_fail, 0))                        AS otp_fail_per_started,
           COUNT(d1.user_id)                                 AS d1_eligible,
           AVG(d1.active_d1)                                 AS d1_retention
    FROM users u
    LEFT JOIN otp_fail o ON o.user_id = u.user_id
    LEFT JOIN d1         ON d1.user_id = u.user_id
    GROUP BY 1, 2, 3
)
SELECT
    app_version, device_os, signup_method, started, registered,
    ROUND(completion_rate, 4)                    AS completion_rate,
    ROUND(otp_fail_per_started, 3)               AS otp_fail_per_started,
    d1_eligible,
    ROUND(d1_retention, 4)                       AS d1_retention,
    CASE WHEN started >= 200 THEN
         ROUND(100 * (completion_rate - AVG(CASE WHEN started >= 200 THEN completion_rate END) OVER (PARTITION BY device_os, signup_method)), 2) END
                                                 AS completion_vs_peers_pp,
    CASE WHEN started >= 200 THEN
         ROUND(100 * (d1_retention - AVG(CASE WHEN started >= 200 THEN d1_retention END) OVER (PARTITION BY device_os, signup_method)), 2) END
                                                 AS d1_vs_peers_pp
FROM cell
ORDER BY app_version, device_os, signup_method;
