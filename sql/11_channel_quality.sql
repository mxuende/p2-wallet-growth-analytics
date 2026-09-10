-- ============================================================
-- 11 渠道质量：留存、净充值、获客成本、手续费回本
-- ------------------------------------------------------------
-- 业务问题：
--   钱该往哪个渠道投？"便宜"的渠道（获客成本低）不一定好——要看带来的用户是否留得住、是否带来资金与收入。
--   怎么把渠道的"量、质、成本、回本"放在一张表里比较？
-- SQL 知识点：
--   先造一张"每个用户一行"的宽表（CTE），再按渠道汇总——分析型 SQL 最常见的两步走；
--   多个 LEFT JOIN 聚合子表；条件聚合；对"观察期不够"的人做口径限定（只统计观察满 30/90 天的人）。
-- 结果怎么读：
--   registered_users = 完成注册人数；cac_per_registered_usd = 渠道买量总成本 ÷ 完成注册人数
--   （成本按"开始注册的所有人"累加，因为放弃注册的人也花了钱买量；organic 没有买量成本 = 0）。
--   d1/d7/d30_retention = 注册第 N 天当天活跃比例（观察满的人）。
--   net_deposit_30d = 注册后 30 天内（第 0–29 天）人均净充值（成功充值 − 成功提现）；
--   fee_rev_30d / fee_rev_90d = 注册后 30 / 90 天内人均净手续费收入（fee − coupon），只含观察满 30 / 90 天的人；
--   ltv30_to_cac / ltv90_to_cac = 手续费收入 / CAC，> 1 表示这个渠道已经回本（organic 没有 CAC，留空）。
--   局限：LTV 只是毛手续费收入（扣了券），没有扣除 Aurora 代付的 gas（gas_sponsored = TRUE 的交易），
--   所以"回本"偏乐观；7 天留存与 07 同口径（观察满 7 天），30 天指标只含观察满 30 天的人。
--   一句话判读：量大价低的渠道如果留存和净充值都最低，ltv/CAC 往往也最差——别被"便宜"迷惑。
-- ============================================================
WITH data_end AS (SELECT MAX(CAST(event_ts AS DATE)) AS last_day FROM events),
cost AS (                     -- 渠道的买量总成本：包含放弃注册的人
    SELECT channel, SUM(acquisition_cost_usd) AS total_cost_usd, COUNT(*) AS started_signups
    FROM users
    GROUP BY channel
),
reg AS (                      -- 每个注册用户一行，带上是否观察满 30/90 天
    SELECT u.user_id, u.channel,
           CAST(u.register_complete_ts AS DATE) AS d0,
           CAST(u.register_complete_ts AS DATE) + 1  <= d.last_day AS obs1,
           CAST(u.register_complete_ts AS DATE) + 7  <= d.last_day AS obs7,
           CAST(u.register_complete_ts AS DATE) + 30 <= d.last_day AS obs30,
           CAST(u.register_complete_ts AS DATE) + 90 <= d.last_day AS obs90
    FROM users u CROSS JOIN data_end d
    WHERE u.is_registered
),
act AS (                      -- 每个用户在注册后第 1/7/30 天是否活跃
    SELECT r.user_id,
           MAX(CASE WHEN CAST(e.event_ts AS DATE) - r.d0 = 1  THEN 1 ELSE 0 END) AS a1,
           MAX(CASE WHEN CAST(e.event_ts AS DATE) - r.d0 = 7  THEN 1 ELSE 0 END) AS a7,
           MAX(CASE WHEN CAST(e.event_ts AS DATE) - r.d0 = 30 THEN 1 ELSE 0 END) AS a30
    FROM reg r
    JOIN events e ON e.user_id = r.user_id AND e.event_name = 'app_open'
    GROUP BY r.user_id
),
money AS (                    -- 每个用户注册后 30 / 90 天内的净充值与净手续费
    SELECT r.user_id,
           SUM(CASE WHEN t.tx_type = 'deposit'  AND CAST(t.tx_ts AS DATE) - r.d0 < 30 THEN t.amount_usd
                    WHEN t.tx_type = 'withdraw' AND CAST(t.tx_ts AS DATE) - r.d0 < 30 THEN -t.amount_usd
                    ELSE 0 END)                                                        AS net_dep30,
           SUM(CASE WHEN CAST(t.tx_ts AS DATE) - r.d0 < 30 THEN t.fee_usd - t.coupon_discount_usd ELSE 0 END) AS fee30,
           SUM(CASE WHEN CAST(t.tx_ts AS DATE) - r.d0 < 90 THEN t.fee_usd - t.coupon_discount_usd ELSE 0 END) AS fee90
    FROM reg r
    JOIN transactions t ON t.user_id = r.user_id AND t.status = 'success'
    GROUP BY r.user_id
),
per_user AS (                 -- 宽表：一人一行
    SELECT r.channel, r.obs1, r.obs7, r.obs30, r.obs90,
           COALESCE(a.a1, 0) AS a1, COALESCE(a.a7, 0) AS a7, COALESCE(a.a30, 0) AS a30,
           COALESCE(m.net_dep30, 0) AS net_dep30, COALESCE(m.fee30, 0) AS fee30, COALESCE(m.fee90, 0) AS fee90
    FROM reg r
    LEFT JOIN act   a ON a.user_id = r.user_id
    LEFT JOIN money m ON m.user_id = r.user_id
),
agg AS (
    SELECT channel,
           COUNT(*)                                                      AS registered_users,
           AVG(CASE WHEN obs1  THEN a1  END)                             AS d1_retention,
           AVG(CASE WHEN obs7  THEN a7  END)                             AS d7_retention,   -- 与 07 同口径：观察满 7 天就进分母
           AVG(CASE WHEN obs30 THEN a30 END)                             AS d30_retention,
           AVG(CASE WHEN obs30 THEN net_dep30 END)                       AS net_deposit_30d,
           AVG(CASE WHEN obs30 THEN fee30 END)                           AS fee_rev_30d,
           AVG(CASE WHEN obs90 THEN fee90 END)                           AS fee_rev_90d
    FROM per_user
    GROUP BY channel
)
SELECT
    g.channel,
    c.started_signups,
    g.registered_users,
    ROUND(c.total_cost_usd / g.registered_users, 3)           AS cac_per_registered_usd,
    ROUND(g.d1_retention, 4)                                  AS d1_retention,
    ROUND(g.d7_retention, 4)                                  AS d7_retention,
    ROUND(g.d30_retention, 4)                                 AS d30_retention,
    ROUND(g.net_deposit_30d, 2)                               AS net_deposit_30d_per_user_usd,
    ROUND(g.fee_rev_30d, 3)                                   AS fee_rev_30d_per_user_usd,
    ROUND(g.fee_rev_90d, 3)                                   AS fee_rev_90d_per_user_usd,
    ROUND(g.fee_rev_30d / NULLIF(c.total_cost_usd / g.registered_users, 0), 3) AS ltv30_to_cac,
    ROUND(g.fee_rev_90d / NULLIF(c.total_cost_usd / g.registered_users, 0), 3) AS ltv90_to_cac
FROM agg g
JOIN cost c ON c.channel = g.channel
ORDER BY g.registered_users DESC, g.channel;
