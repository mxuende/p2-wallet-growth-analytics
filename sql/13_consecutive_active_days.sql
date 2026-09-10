-- ============================================================
-- 13 连续活跃天数（经典题型：日期 − ROW_NUMBER 分组法）
-- ------------------------------------------------------------
-- 业务问题：
--   每个用户最长连续活跃了多少天？"连续 7 天活跃"的用户有多少？（习惯养成、签到类活动的基础指标。）
-- SQL 知识点（常见要点）：
--   把"连续"问题变成"分组"问题：对每个用户的活跃日期（已去重）按日期排序编号 rn = 1,2,3…，
--   则 日期 − rn 对于"连续的日期"是同一个常数。例如：
--       日期   1/1 1/2 1/3 1/6 1/7        rn = 1 2 3 4 5
--       日期−rn 12/31 12/31 12/31 1/2 1/2 → 前三天同一组（连续 3 天），后两天另一组（连续 2 天）
--   然后按 (user_id, 日期−rn) GROUP BY 数行数就是每段连续天数，再取每人最大值。
--   写法提示：DuckDB/PostgreSQL 里 DATE − 整数 = 日期；MySQL 用 DATE_SUB(d, INTERVAL rn DAY)。
--   必须先对日期去重（DISTINCT），否则一天多次打开会让 rn 多跳一格、算错。
-- 结果怎么读：
--   每行 = "最长连续活跃天数 = N" 的人群：users 是人数，share_of_users 是占比，
--   share_at_least 是"最长连续 ≥ N 天"的累计占比（窗口函数 SUM() OVER 倒着累加）。
--   例如 max_streak_days = 1 的人只有"孤立的活跃日"，没有连续两天活跃过。只含完成注册的用户。
-- ============================================================
WITH active_days AS (         -- ① 注册用户去重后的活跃日
    SELECT DISTINCT e.user_id, CAST(e.event_ts AS DATE) AS active_date
    FROM events e
    JOIN users u ON u.user_id = e.user_id AND u.is_registered
    WHERE e.event_name = 'app_open'
),
numbered AS (                 -- ② 每个用户内部按日期编号
    SELECT user_id, active_date,
           ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY active_date) AS rn
    FROM active_days
),
streaks AS (                  -- ③ 日期 − rn 相同 = 同一段连续区间；数行数 = 这一段的天数
    SELECT user_id,
           active_date - CAST(rn AS INTEGER) AS grp,
           COUNT(*)                          AS streak_days,
           MIN(active_date)                  AS streak_start
    FROM numbered
    GROUP BY user_id, active_date - CAST(rn AS INTEGER)
),
user_max AS (                 -- ④ 每个用户最长的一段
    SELECT user_id, MAX(streak_days) AS max_streak_days
    FROM streaks
    GROUP BY user_id
)
SELECT
    max_streak_days,
    COUNT(*)                                                         AS users,
    ROUND(COUNT(*) * 1.0 / SUM(COUNT(*)) OVER (), 4)                 AS share_of_users,
    ROUND(SUM(COUNT(*)) OVER (ORDER BY max_streak_days DESC) * 1.0
          / SUM(COUNT(*)) OVER (), 4)                                AS share_at_least
FROM user_max
GROUP BY max_streak_days
ORDER BY max_streak_days;
