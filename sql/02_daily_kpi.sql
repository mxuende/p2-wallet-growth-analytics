-- ============================================================
-- 02 日报 KPI：每天的 DAU、新增、交易用户、净充值、净手续费收入
-- ------------------------------------------------------------
-- 业务问题：
--   每天早上运营/产品要看的"一张表"：昨天多少人活跃、多少新用户、钱进出多少、赚了多少手续费？
-- SQL 知识点：
--   CTE（WITH ... AS）把大问题拆成小块；COUNT(DISTINCT)；CAST(ts AS DATE) 取日期；
--   LEFT JOIN 按日期把几块拼起来；COALESCE 把"当天没有数据"的 NULL 变成 0。
-- 结果怎么读：
--   dau = 当天有 app_open 的人数（活跃 = 打开 App，不等于交易）。
--   new_registered = 当天完成注册的人数（用 register_complete_ts，不含放弃者）。
--   transacting_users = 当天有成功资金操作的人数（不含后台自动的 earn_redeem）。
--   net_deposit_usd = 充值 − 提现（只算 status='success'，转出不算在内）。
--   net_fee_revenue_usd = 毛服务费 fee_usd − 召回券抵扣 coupon_discount_usd；gas 不是收入。
--   所有日期都是 UTC 自然日。
-- ============================================================
WITH calendar AS (            -- 日历：有打开事件的每一天（模拟期间每天都有）
    SELECT DISTINCT CAST(event_ts AS DATE) AS date
    FROM events
    WHERE event_name = 'app_open'
),
active AS (                   -- DAU：当天去重后的活跃人数
    SELECT CAST(event_ts AS DATE) AS date,
           COUNT(DISTINCT user_id) AS dau
    FROM events
    WHERE event_name = 'app_open'
    GROUP BY 1
),
signups AS (                  -- 新增：按"完成注册"那天算
    SELECT CAST(register_complete_ts AS DATE) AS date,
           COUNT(*) AS new_registered
    FROM users
    WHERE is_registered
    GROUP BY 1
),
tx AS (                       -- 交易：一次扫描 transactions 算出所有金额指标
    SELECT CAST(tx_ts AS DATE) AS date,
           COUNT(DISTINCT CASE WHEN status = 'success' AND tx_type <> 'earn_redeem' THEN user_id END)
                                                              AS transacting_users,
           CAST(SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS BIGINT) AS tx_success,
           CAST(SUM(CASE WHEN status = 'failed'  THEN 1 ELSE 0 END) AS BIGINT) AS tx_failed,
           SUM(CASE WHEN status = 'success' AND tx_type = 'deposit'  THEN amount_usd ELSE 0 END) AS deposit_usd,
           SUM(CASE WHEN status = 'success' AND tx_type = 'withdraw' THEN amount_usd ELSE 0 END) AS withdraw_usd,
           SUM(CASE WHEN status = 'success' THEN fee_usd ELSE 0 END)             AS gross_fee_usd,
           SUM(CASE WHEN status = 'success' THEN coupon_discount_usd ELSE 0 END) AS coupon_cost_usd
    FROM transactions
    GROUP BY 1
)
SELECT
    c.date,
    COALESCE(a.dau, 0)                          AS dau,
    COALESCE(s.new_registered, 0)               AS new_registered,
    COALESCE(t.transacting_users, 0)            AS transacting_users,
    COALESCE(t.tx_success, 0)                   AS tx_success,
    COALESCE(t.tx_failed, 0)                    AS tx_failed,
    ROUND(COALESCE(t.deposit_usd, 0), 2)        AS deposit_usd,
    ROUND(COALESCE(t.withdraw_usd, 0), 2)       AS withdraw_usd,
    ROUND(COALESCE(t.deposit_usd, 0) - COALESCE(t.withdraw_usd, 0), 2) AS net_deposit_usd,
    ROUND(COALESCE(t.gross_fee_usd, 0), 2)      AS gross_fee_usd,
    ROUND(COALESCE(t.coupon_cost_usd, 0), 2)    AS coupon_cost_usd,
    ROUND(COALESCE(t.gross_fee_usd, 0) - COALESCE(t.coupon_cost_usd, 0), 2) AS net_fee_revenue_usd
FROM calendar c
LEFT JOIN active  a ON a.date = c.date      -- 以日历为主表 LEFT JOIN：哪天没数据也不会丢行
LEFT JOIN signups s ON s.date = c.date
LEFT JOIN tx      t ON t.date = c.date
ORDER BY c.date;
