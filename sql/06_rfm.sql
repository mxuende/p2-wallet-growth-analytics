-- ============================================================
-- 06 RFM 用户分层：谁是核心用户、谁快流失了
-- ------------------------------------------------------------
-- 业务问题：
--   把有过成功交易的用户按"最近一次交易多久前（R）、交易几次（F）、交易多少钱（M）"分层，
--   找出核心用户、即将流失的高价值用户，给运营分层触达提供名单依据。
-- SQL 知识点：
--   CTE 逐步构造指标；用 CASE WHEN 固定阈值分档（并附 NTILE 为什么在并列严重时不可靠）；
--   CASE WHEN 把分数翻译成业务标签；窗口函数 SUM() OVER () 求"占总体的比例"。
-- 结果怎么读：
--   R/F 都是 1–4 分，4 最好，用"业务分档"而不是 NTILE：
--     R（最近一笔成功交易距数据截止日）：≤7 天=4，8–30 天=3，31–60 天=2，>60 天=1；
--     F（成功交易笔数）：7 笔以上=4，4–6 笔=3，2–3 笔=2，1 笔=1。
--   M（累计成交额）不参与分层，只用来看每个层的价值。
--   segment 规则：R≥3 且 F≥3 = champions（核心）；R≤2 且 F≥3 = at_risk（高频但已沉默，最该召回）；
--   R≥3 且 F≤2 = new_or_light（新近/轻度）；其余 = hibernating（沉睡）。
--   user_share / fee_share 对比"人数占比"与"手续费贡献占比"，常见现象是少数用户贡献大部分收入。
--   为什么不用 NTILE 打分：F 是只有几十种取值的整数，大量用户的 F 完全相同（比如 3 笔的人有几千个）。
--   NTILE 要求"每档人数相等"，遇到并列只能把相同 F 的人硬拆到不同档——而拆的依据只能是排序里的决胜键
--   （若用 user_id，就变成"注册早的人分数系统性偏低"，纯属人为假象）。数据并列严重时，要么用有业务含义的固定阈值分档
--   （本文件做法，可解释、可复现、新旧数据口径一致），要么接受不等分的分位数阈值。这是一个常见的坑。
-- ============================================================
WITH data_end AS (
    SELECT MAX(CAST(tx_ts AS DATE)) AS as_of FROM transactions
),
user_rfm AS (                 -- 每个有成功交易的用户一行：R、F、M 三个原始指标
    SELECT t.user_id,
           MIN(d.as_of) - MAX(CAST(t.tx_ts AS DATE))   AS recency_days,      -- R：最近一笔距今天数
           COUNT(*)                                    AS frequency,         -- F：成功交易笔数
           SUM(t.amount_usd)                           AS monetary_usd,      -- M：累计成交额
           SUM(t.fee_usd - t.coupon_discount_usd)      AS net_fee_usd        -- 该用户贡献的净手续费
    FROM transactions t
    CROSS JOIN data_end d
    WHERE t.status = 'success' AND t.tx_type <> 'earn_redeem'
    GROUP BY t.user_id
),
scored AS (                   -- 业务分档打分：R 越小分越高
    SELECT *,
           CASE WHEN recency_days <= 7  THEN 4 WHEN recency_days <= 30 THEN 3
                WHEN recency_days <= 60 THEN 2 ELSE 1 END AS r_score,
           CASE WHEN frequency >= 7 THEN 4 WHEN frequency >= 4 THEN 3
                WHEN frequency >= 2 THEN 2 ELSE 1 END     AS f_score
    FROM user_rfm
),
labeled AS (
    SELECT *,
           CASE WHEN r_score >= 3 AND f_score >= 3 THEN 'champions'
                WHEN r_score <= 2 AND f_score >= 3 THEN 'at_risk'
                WHEN r_score >= 3 AND f_score <= 2 THEN 'new_or_light'
                ELSE 'hibernating' END AS segment
    FROM scored
)
SELECT
    segment,
    COUNT(*)                                          AS users,
    ROUND(COUNT(*) * 1.0 / SUM(COUNT(*)) OVER (), 4)  AS user_share,
    ROUND(AVG(recency_days), 1)                       AS avg_recency_days,
    ROUND(AVG(frequency), 1)                          AS avg_frequency,
    ROUND(AVG(monetary_usd), 0)                       AS avg_monetary_usd,
    ROUND(SUM(net_fee_usd) / SUM(SUM(net_fee_usd)) OVER (), 4) AS fee_share
FROM labeled
GROUP BY segment
ORDER BY users DESC, segment;
