-- ============================================================
-- 08 回流概率曲线：连续 k 天没打开 App 的人，接下来 14 天还会回来吗？
-- ------------------------------------------------------------
-- 业务问题：
--   "流失"到底怎么定义？连续 7 天不活跃？30 天？不能拍脑袋——要看数据：
--   当一个人已经沉默了 k 天，他之后回来的概率有多大？概率降到足够低（接近"回不来了"）的那个 k，
--   就是合理的流失定义。（k 的具体取值由专题分析读这张表后确定，写进 docs/metrics_dictionary.md。）
-- SQL 知识点：
--   LEAD() 找"下一个活跃日"，把每个人的活跃记录变成一段段"沉默区间"；
--   generate_series 造出 k = 1..60 的序列，再用"不等式 JOIN"让每段沉默区间对所有 k 各参与一次；
--   对"右删失"（观察期结束时还没回来，不知道以后会不会回）的处理：只统计后面 14 天窗口已完整观察到的区间。
-- 结果怎么读：
--   at_risk = 已经连续沉默 ≥ k 天、且之后 14 天能被完整观察到的"沉默区间"个数；
--   returned_14d = 其中在随后 14 天内回来的个数；p_return_14d = returned_14d / at_risk。
--   曲线一般随 k 增大先快速下降再趋平；趋平的位置附近就是流失定义的候选 k。
--   一个人可以有多段沉默区间（沉默、回来、再沉默），每段独立计一次；只含完成注册的用户。
-- ============================================================
WITH data_end AS (
    SELECT MAX(CAST(event_ts AS DATE)) AS last_day FROM events
),
active_days AS (              -- 注册用户的活跃日（去重）
    SELECT DISTINCT e.user_id, CAST(e.event_ts AS DATE) AS active_date
    FROM events e
    JOIN users u ON u.user_id = e.user_id AND u.is_registered
    WHERE e.event_name = 'app_open'
),
spells AS (                   -- 每个活跃日 → 到下一个活跃日之间的"沉默区间"
    SELECT user_id,
           active_date                                                     AS last_active,
           LEAD(active_date) OVER (PARTITION BY user_id ORDER BY active_date) AS next_active
    FROM active_days
),
spell_len AS (                -- gap_days = 中间连续没打开的天数；最后一个活跃日之后没有下一次（next_active 为空）
    SELECT s.user_id, s.last_active,
           s.next_active IS NOT NULL                                   AS came_back,
           COALESCE(s.next_active - s.last_active - 1,
                    e.last_day - s.last_active)                        AS gap_days   -- 删失区间：到数据截止日为止已沉默的天数
    FROM spells s
    CROSS JOIN data_end e
),
ks AS (SELECT CAST(k AS INTEGER) AS k FROM generate_series(1, 60) AS t(k))   -- 候选的流失天数 k = 1..60
SELECT
    ks.k                                                                   AS inactive_days_k,
    COUNT(*)                                                               AS at_risk,
    CAST(SUM(CASE WHEN l.came_back AND l.gap_days <= ks.k + 13 THEN 1 ELSE 0 END) AS BIGINT) AS returned_14d,
    ROUND(SUM(CASE WHEN l.came_back AND l.gap_days <= ks.k + 13 THEN 1 ELSE 0 END) * 1.0
          / COUNT(*), 4)                                                   AS p_return_14d
FROM spell_len l
JOIN ks ON l.gap_days >= ks.k                                  -- 区间至少沉默了 k 天
CROSS JOIN data_end e
WHERE l.last_active + ks.k + 14 <= e.last_day                  -- 沉默满 k 天之后还有完整的 14 天可观察
GROUP BY ks.k
ORDER BY ks.k;
