-- ============================================================
-- 07 队列留存：每周注册的新用户，第 1 / 7 / 14 / 30 天还有多少人回来
-- ------------------------------------------------------------
-- 业务问题：
--   新用户留得住吗？不同时间注册的"队列"（cohort）留存是在变好还是变差？
--   （留存下降要排查，这张表是第一步：先确认"哪一周的队列"出了问题，再去 09/10 下钻原因。）
-- SQL 知识点：
--   队列分析的标准写法：①每人一个 D0（注册日）→ ②每人每个活跃日 → ③用"活跃日 − D0 = n"判断第 n 天是否回来；
--   条件聚合（SUM(CASE WHEN ...)）一次算出多个 Dn；ROLLUP 在分组结果最后补一行"总计"；
--   日期相减得到整数天数（DuckDB / PostgreSQL 写法；MySQL 用 DATEDIFF，SQL Server 用 DATEDIFF(day,...)）。
-- 结果怎么读：
--   每行一个注册周（周一开始）的队列；cohort_week = 'ALL' 是全部用户的合计。
--   dN_retention = 第 N 天（注册日后第 N 个自然日，UTC）有 app_open 的人数 / 观察期已满 N 天的人数。
--   观察不满 N 天的用户不进分母（最近注册的人还没到第 N 天，不能算成"没回来"）；全都不满时为空。
--   只含完成注册的用户（is_registered），放弃注册的人不是"新用户"；D0 用完成注册的日期。
--   这里 Dn 是"第 n 天当天"留存（点留存），不是"n 天内任意一天"的区间留存，口径见 docs/metrics_dictionary.md。
-- ============================================================
WITH data_end AS (            -- 数据的最后一天：判断一个用户的第 n 天"有没有观察到"
    SELECT MAX(CAST(event_ts AS DATE)) AS last_day
    FROM events
),
cohort AS (                   -- ① 每个注册用户一行：D0 和所属的注册周
    SELECT user_id,
           CAST(register_complete_ts AS DATE)                     AS d0,
           DATE_TRUNC('week', CAST(register_complete_ts AS DATE)) AS cohort_week
    FROM users
    WHERE is_registered
),
active_days AS (              -- ② 每个"用户 × 活跃日"一行（先去重，一天打开 10 次也只算 1）
    SELECT DISTINCT user_id, CAST(event_ts AS DATE) AS active_date
    FROM events
    WHERE event_name = 'app_open'
),
user_flags AS (               -- ③ 每个用户一行：第 1/7/14/30 天是否活跃（1/0）
    SELECT c.user_id, c.cohort_week, c.d0,
           MAX(CASE WHEN a.active_date - c.d0 = 1  THEN 1 ELSE 0 END) AS a1,
           MAX(CASE WHEN a.active_date - c.d0 = 7  THEN 1 ELSE 0 END) AS a7,
           MAX(CASE WHEN a.active_date - c.d0 = 14 THEN 1 ELSE 0 END) AS a14,
           MAX(CASE WHEN a.active_date - c.d0 = 30 THEN 1 ELSE 0 END) AS a30
    FROM cohort c
    LEFT JOIN active_days a ON a.user_id = c.user_id AND a.active_date > c.d0
    GROUP BY c.user_id, c.cohort_week, c.d0
),
eligible AS (                 -- ④ 标记每个用户的第 n 天是否已经观察得到
    SELECT f.*,
           CASE WHEN f.d0 + 1  <= e.last_day THEN 1 ELSE 0 END AS ok1,
           CASE WHEN f.d0 + 7  <= e.last_day THEN 1 ELSE 0 END AS ok7,
           CASE WHEN f.d0 + 14 <= e.last_day THEN 1 ELSE 0 END AS ok14,
           CASE WHEN f.d0 + 30 <= e.last_day THEN 1 ELSE 0 END AS ok30
    FROM user_flags f
    CROSS JOIN data_end e
)
SELECT
    COALESCE(CAST(CAST(cohort_week AS DATE) AS VARCHAR), 'ALL') AS cohort_week,  -- ROLLUP 的合计行 cohort_week 为 NULL
    COUNT(*)                                                      AS cohort_size,
    ROUND(SUM(a1  * ok1)  * 1.0 / NULLIF(SUM(ok1),  0), 4)        AS d1_retention,
    ROUND(SUM(a7  * ok7)  * 1.0 / NULLIF(SUM(ok7),  0), 4)        AS d7_retention,
    ROUND(SUM(a14 * ok14) * 1.0 / NULLIF(SUM(ok14), 0), 4)        AS d14_retention,
    ROUND(SUM(a30 * ok30) * 1.0 / NULLIF(SUM(ok30), 0), 4)        AS d30_retention
FROM eligible
GROUP BY ROLLUP (cohort_week)
ORDER BY CASE WHEN cohort_week IS NULL THEN 1 ELSE 0 END, cohort_week;
