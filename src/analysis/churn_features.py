"""流失预测的特征工程：在"快照日"只用快照之前的数据构造特征，标签窗口严格在快照之后。

背景：
    运营想每周拿到一份"未来最可能流失的用户名单"，提前干预。模型上线后，它在快照日能看到的
    只有快照之前的数据，所以训练时也必须这样——否则就是"偷看了未来"（数据泄漏），
    离线 AUC 很好看，上线就崩。

口径（k 来自 notebook 01 的流失定义）：
- 人群：快照日已注册满 7 天、且还没流失（距上次打开 ≤ k 天）的用户；
- 标签：快照日起 k 天内（[快照, 快照 + k 天)）一次都没打开 App = 1（流失），否则 0；
- 特征：全部来自快照之前（事件、交易 < 快照时刻；净值只用快照前一天及更早的收盘值）。
  每行还记录 max_input_ts（这一行特征用到的最晚时间戳），测试里核对它 < 标签窗口开始。

特征为什么这么选（都是"业务上说得通的流失前兆"，阈值和形式都没有参考标准答案）：
- 近况：距上次打开天数、近 7/30 天活跃天数、近 30 天会话数、近 30 天点推送数——习惯在减弱吗？
- 资产与使用深度：累计充值、近 30 天/累计成功交易数、当前净值、14 天净值变化——钱还在不在、在不在用？
- 体验：跨链失败次数、其他失败交易数、单笔最高成本占比（服务费 + gas）/金额、累计成本——有没有被坑过？
- 安全设置：是否开启生物识别、是否完成恢复备份——用户把钱包"当真"了吗？
- 注册摩擦：注册时验证码失败次数；画像：渠道、地区、系统、注册方式、注册天数。
"""
import pandas as pd

NUMERIC = ["tenure_days", "days_since_open", "active_days_7", "active_days_30", "sessions_30",
           "push_clicks_30", "n_tx_30", "n_tx_total", "deposit_usd_total", "nw_now", "nw_change_14d",
           "failed_bridge_total", "failed_other_total", "max_cost_ratio", "total_cost_usd",
           "bio_enabled", "backup_done", "otp_failures"]
CATEGORICAL = ["channel", "country_tier", "device_os", "signup_method"]
FEATURE_CN = {"tenure_days": "注册天数", "days_since_open": "距上次打开天数", "active_days_7": "近 7 天活跃天数",
              "active_days_30": "近 30 天活跃天数", "sessions_30": "近 30 天打开次数", "push_clicks_30": "近 30 天点推送次数",
              "n_tx_30": "近 30 天成功交易数", "n_tx_total": "累计成功交易数", "deposit_usd_total": "累计充值金额",
              "nw_now": "当前净值", "nw_change_14d": "14 天净值变化率", "failed_bridge_total": "跨链失败次数",
              "failed_other_total": "其他失败交易数", "max_cost_ratio": "单笔最高成本占比",
              "total_cost_usd": "累计手续费+gas", "bio_enabled": "已开生物识别", "backup_done": "已完成恢复备份",
              "otp_failures": "注册时验证码失败次数", "channel": "渠道", "country_tier": "地区",
              "device_os": "系统", "signup_method": "注册方式"}
NW_FLOOR_USD = 10.0      # 14 天前净值低于 $10 时不算变化率：分母太小，几分钱的波动就是 ±100%

FEATURE_SQL = """
WITH p AS (SELECT CAST($snap AS TIMESTAMP) AS s, CAST($snap AS DATE) AS sd),
pop AS (                                   -- 人群：快照时已注册满 7 天
    SELECT u.user_id, u.channel, u.country_tier, u.device_os, u.signup_method, u.register_complete_ts,
           date_diff('day', CAST(u.register_complete_ts AS DATE), p.sd) AS tenure_days
    FROM users u, p
    WHERE u.is_registered AND u.register_complete_ts < p.s - INTERVAL 7 DAY
),
opens AS (                                 -- 只取快照之前的打开记录
    SELECT e.user_id, e.event_ts FROM events e, p WHERE e.event_name = 'app_open' AND e.event_ts < p.s
),
recency AS (
    SELECT o.user_id, MAX(o.event_ts) AS last_open_ts,
           date_diff('day', CAST(MAX(o.event_ts) AS DATE), p.sd) AS days_since_open,
           COUNT(DISTINCT CASE WHEN o.event_ts >= p.s - INTERVAL 7 DAY THEN CAST(o.event_ts AS DATE) END)
               AS active_days_7,
           COUNT(DISTINCT CASE WHEN o.event_ts >= p.s - INTERVAL 30 DAY THEN CAST(o.event_ts AS DATE) END)
               AS active_days_30,
           COUNT(CASE WHEN o.event_ts >= p.s - INTERVAL 30 DAY THEN 1 END) AS sessions_30
    FROM opens o, p GROUP BY o.user_id, p.s, p.sd
),
ev AS (                                    -- 其他事件：安全设置、注册摩擦、推送互动
    SELECT e.user_id, MAX(e.event_ts) AS last_event_ts,
           MAX(CASE WHEN e.event_name = 'biometric_enabled' THEN 1 ELSE 0 END) AS bio_enabled,
           MAX(CASE WHEN e.event_name = 'backup_completed' THEN 1 ELSE 0 END) AS backup_done,
           COUNT(CASE WHEN e.event_name = 'otp_sent' AND e.error_code IS NOT NULL THEN 1 END) AS otp_failures,
           COUNT(CASE WHEN e.event_name = 'push_clicked' AND e.event_ts >= p.s - INTERVAL 30 DAY THEN 1 END)
               AS push_clicks_30
    FROM events e, p
    WHERE e.event_ts < p.s
      AND e.event_name IN ('biometric_enabled', 'backup_completed', 'otp_sent', 'push_clicked')
    GROUP BY e.user_id
),
tx AS (                                    -- 交易：使用深度 + 体验（失败、成本）
    SELECT t.user_id, MAX(t.tx_ts) AS last_tx_ts,
           COUNT(CASE WHEN t.status = 'success' AND t.tx_type <> 'earn_redeem'
                       AND t.tx_ts >= p.s - INTERVAL 30 DAY THEN 1 END) AS n_tx_30,
           COUNT(CASE WHEN t.status = 'success' AND t.tx_type <> 'earn_redeem' THEN 1 END) AS n_tx_total,
           SUM(CASE WHEN t.status = 'success' AND t.tx_type = 'deposit' THEN t.amount_usd ELSE 0 END)
               AS deposit_usd_total,
           COUNT(CASE WHEN t.status = 'failed' AND t.tx_type = 'bridge' THEN 1 END) AS failed_bridge_total,
           COUNT(CASE WHEN t.status = 'failed' AND t.tx_type <> 'bridge' THEN 1 END) AS failed_other_total,
           MAX(CASE WHEN t.status = 'success' AND t.amount_usd > 0
                     AND t.tx_type IN ('swap', 'bridge', 'transfer_out', 'withdraw')
                    THEN LEAST((t.fee_usd + t.gas_usd) / t.amount_usd, 1.0) END) AS max_cost_ratio,
           SUM(CASE WHEN t.status = 'success' THEN t.fee_usd + t.gas_usd ELSE 0 END) AS total_cost_usd
    FROM transactions t, p WHERE t.tx_ts < p.s GROUP BY t.user_id
),
nw AS (                                    -- 净值：快照前一天和前 15 天的收盘值（都在快照之前就已知）
    SELECT b.user_id, MAX(b.date) AS last_bal_date,
           MAX(CASE WHEN b.date = p.sd - 1 THEN b.net_worth_usd END) AS nw_now,
           MAX(CASE WHEN b.date = p.sd - 15 THEN b.net_worth_usd END) AS nw_15d_ago
    FROM balance_daily b, p WHERE b.date IN (p.sd - 1, p.sd - 15) GROUP BY b.user_id
),
future AS (                                -- 标签：快照后 k 天内有没有打开过（只有这一段看未来）
    SELECT DISTINCT e.user_id FROM events e, p
    WHERE e.event_name = 'app_open' AND e.event_ts >= p.s AND e.event_ts < p.s + to_days(CAST($k AS INTEGER))
)
SELECT pop.user_id, pop.channel, pop.country_tier, pop.device_os, pop.signup_method, pop.tenure_days,
       r.days_since_open, r.active_days_7, r.active_days_30, r.sessions_30,
       COALESCE(ev.push_clicks_30, 0) AS push_clicks_30,
       COALESCE(tx.n_tx_30, 0) AS n_tx_30, COALESCE(tx.n_tx_total, 0) AS n_tx_total,
       COALESCE(tx.deposit_usd_total, 0) AS deposit_usd_total,
       COALESCE(nw.nw_now, 0) AS nw_now, COALESCE(nw.nw_15d_ago, 0) AS nw_15d_ago,
       COALESCE(tx.failed_bridge_total, 0) AS failed_bridge_total,
       COALESCE(tx.failed_other_total, 0) AS failed_other_total,
       COALESCE(tx.max_cost_ratio, 0) AS max_cost_ratio, COALESCE(tx.total_cost_usd, 0) AS total_cost_usd,
       COALESCE(ev.bio_enabled, 0) AS bio_enabled, COALESCE(ev.backup_done, 0) AS backup_done,
       COALESCE(ev.otp_failures, 0) AS otp_failures,
       GREATEST(r.last_open_ts, COALESCE(ev.last_event_ts, r.last_open_ts), COALESCE(tx.last_tx_ts, r.last_open_ts),
                COALESCE(CAST(nw.last_bal_date AS TIMESTAMP) + INTERVAL 86399 SECOND, r.last_open_ts))
           AS max_input_ts,
       CASE WHEN f.user_id IS NULL THEN 1 ELSE 0 END AS churned
FROM pop
JOIN recency r USING (user_id)
LEFT JOIN ev USING (user_id) LEFT JOIN tx USING (user_id) LEFT JOIN nw USING (user_id)
LEFT JOIN future f USING (user_id)
WHERE r.days_since_open <= CAST($k AS INTEGER)          -- 还没流失（沉默不到 k 天）的人才需要预测
ORDER BY pop.user_id
"""


def snapshot_features(con, snapshot, label_days):
    """一个快照日的特征 + 标签。label_days = 流失定义 k（标签窗口长度）。"""
    df = con.execute(FEATURE_SQL, {"snap": str(snapshot), "k": int(label_days)}).df()
    snap = pd.Timestamp(snapshot)
    # 14 天净值变化率：起点太小时记 0（见 NW_FLOOR_USD 的说明）；下跌为负数。
    # 上限截到 +200%：大额充值会让变化率变成几百倍，这种极端值对"流失"没有额外信息，却会拉偏逻辑回归
    base = df["nw_15d_ago"]
    change = (df["nw_now"] - base) / base.where(base >= NW_FLOOR_USD)
    df["nw_change_14d"] = change.fillna(0.0).clip(-1.0, 2.0)
    df["snapshot"] = snap
    df["label_start"] = snap
    df["label_end"] = snap + pd.Timedelta(days=int(label_days))
    return df.drop(columns=["nw_15d_ago"])


def build_dataset(con, snapshots, label_days):
    """多个快照日的数据上下拼接（同一个用户可以在不同快照各出现一次）。"""
    return pd.concat([snapshot_features(con, s, label_days) for s in snapshots], ignore_index=True)


def check_time_split(train_snapshots, test_snapshot, label_days, last_day):
    """按时间切分的两条硬规则，不满足就报错：
    1. 每个训练快照的标签窗口必须在测试快照之前结束——否则训练标签里含有测试期的信息；
    2. 测试快照的标签窗口必须在数据截止日之前结束——否则标签被右删失，"没回来"可能只是"还没看到"。
    """
    test = pd.Timestamp(test_snapshot)
    for s in train_snapshots:
        if pd.Timestamp(s) + pd.Timedelta(days=label_days) > test:
            raise ValueError(f"训练快照 {s} 的标签窗口越过了测试快照 {test_snapshot}")
    if test + pd.Timedelta(days=label_days) > pd.Timestamp(last_day) + pd.Timedelta(days=1):
        raise ValueError(f"测试快照 {test_snapshot} 的标签窗口超出数据截止日 {last_day}")
