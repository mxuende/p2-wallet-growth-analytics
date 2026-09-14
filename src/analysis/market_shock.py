"""币价大跌周（GT6）：活跃下跌是市场冲击还是产品问题？

背景：某周 DAU 掉了三成，老板第一反应是"是不是新版本出 bug 了？"。
产品问题和市场冲击的"指纹"不一样：
- 产品问题（如 GT2）：只打在某个窄人群上（某系统 × 某注册方式 × 某版本），其他人群正常；
  时间点对得上某次发布；
- 市场冲击：所有系统、版本、渠道、地区、注册方式**一起**下跌，时间点对得上市场指数的下跌；
  而且行为会变形——充值变少、提现变多（用户在"跑"），这是 bug 不会造成的。
本模块先从市场指数里找出跌得最狠的一周（不看活跃数据），再检验活跃下跌是不是"普跌"。
"""
import numpy as np
import pandas as pd

from src.analysis import experiment_stats as XS

DIMS = ["device_os", "app_version", "channel", "signup_method", "country_tier"]

SEGMENT_SQL = """
WITH a AS (   -- 每人每天每个版本一行（升级当天可能两个版本各算一次）
    SELECT DISTINCT e.user_id, CAST(e.event_ts AS DATE) AS d, e.app_version
    FROM events e
    WHERE e.event_name = 'app_open' AND CAST(e.event_ts AS DATE) BETWEEN CAST($s AS DATE) AND CAST($e AS DATE)
)
SELECT a.d, u.device_os, a.app_version, u.channel, u.signup_method, u.country_tier,
       COUNT(DISTINCT a.user_id) AS dau
FROM a JOIN users u USING (user_id) GROUP BY ALL
"""

ACTIVITY_SQL = """
WITH dau AS (SELECT CAST(event_ts AS DATE) AS d, COUNT(DISTINCT user_id) AS dau
             FROM events WHERE event_name = 'app_open' GROUP BY 1),
tx AS (SELECT CAST(tx_ts AS DATE) AS d,
              COUNT(CASE WHEN tx_type = 'deposit' THEN 1 END)  AS deposit_tx,
              COUNT(CASE WHEN tx_type = 'withdraw' THEN 1 END) AS withdraw_tx,
              SUM(CASE WHEN tx_type = 'deposit' THEN amount_usd WHEN tx_type = 'withdraw' THEN -amount_usd
                       ELSE 0 END) AS net_deposit_usd
       FROM transactions WHERE status = 'success' GROUP BY 1)
SELECT m.date AS d, m.crypto_index, COALESCE(dau.dau, 0) AS dau, COALESCE(tx.deposit_tx, 0) AS deposit_tx,
       COALESCE(tx.withdraw_tx, 0) AS withdraw_tx, COALESCE(tx.net_deposit_usd, 0) AS net_deposit_usd
FROM market_index_daily m LEFT JOIN dau ON dau.d = m.date LEFT JOIN tx ON tx.d = m.date
ORDER BY m.date
"""


def daily_activity(con):
    """每天：市场指数、DAU、成功充值/提现笔数、净充值。"""
    df = con.execute(ACTIVITY_SQL).df()
    df["d"] = pd.to_datetime(df["d"])
    df["index_ret_7d"] = df["crypto_index"] / df["crypto_index"].shift(7) - 1
    return df


def shock_window(con):
    """只看市场指数：7 天累计跌幅最大的那一周（窗口末日 = 7 日收益最低的那天，起点往前推 6 天）。"""
    act = daily_activity(con)
    end = act.loc[act["index_ret_7d"].idxmin(), "d"]
    return {"start": end - pd.Timedelta(days=6), "end": end,
            "index_change_pct": 100 * float(act.loc[act["d"] == end, "index_ret_7d"].iloc[0])}


def _pre(win, pre_days):
    return win["start"] - pd.Timedelta(days=pre_days), win["start"] - pd.Timedelta(days=1)


def behavior_change(con, win, pre_days=14):
    """全体：冲击周 vs 之前 pre_days 天的日均值。人均充值/提现笔数 = 当天笔数 / DAU。"""
    act = daily_activity(con)
    act["deposit_tx_per_dau"] = act["deposit_tx"] / act["dau"]
    act["withdraw_tx_per_dau"] = act["withdraw_tx"] / act["dau"]
    pre_s, pre_e = _pre(win, pre_days)
    pre = act[(act["d"] >= pre_s) & (act["d"] <= pre_e)]
    shock = act[(act["d"] >= win["start"]) & (act["d"] <= win["end"])]
    rows = []
    for m in ["crypto_index", "dau", "deposit_tx_per_dau", "withdraw_tx_per_dau", "net_deposit_usd"]:
        r = XS.welch_diff(shock[m], pre[m])
        rows.append({"metric": m, "pre_mean": pre[m].mean(), "shock_mean": shock[m].mean(),
                     "change_pct": 100 * r["diff"] / abs(pre[m].mean()), "p_value": r["p_value"]})
    return pd.DataFrame(rows)


def segment_change(con, win, pre_days=14, dims=DIMS, min_pre_dau=50):
    """按系统/版本/渠道/注册方式/地区拆 DAU：每个分组冲击周日均 vs 之前日均的变化（%），带 95% CI。

    CI 用"日均 DAU"的 Welch 区间再除以基期均值（把每天当一个观测值）。基期日均 < min_pre_dau 的小分组不看。
    """
    pre_s, _ = _pre(win, pre_days)
    seg = con.execute(SEGMENT_SQL, {"s": str(pre_s.date()), "e": str(win["end"].date())}).df()
    seg["d"] = pd.to_datetime(seg["d"])
    seg["period"] = np.where(seg["d"] >= win["start"], "shock", "pre")
    rows = []
    for dim in dims:
        daily = seg.groupby([dim, "period", "d"])["dau"].sum().reset_index()
        for val, g in daily.groupby(dim):
            pre, shock = g.loc[g["period"] == "pre", "dau"], g.loc[g["period"] == "shock", "dau"]
            # 日期不全的分组（例如冲击周里已经没人用的老版本）按 0 补齐天数
            pre = pre.reindex(range(pre_days), fill_value=0) if len(pre) < pre_days else pre
            shock = shock.reindex(range(7), fill_value=0) if len(shock) < 7 else shock
            if pre.mean() < min_pre_dau or shock.mean() == 0:
                continue
            r = XS.welch_diff(shock, pre)
            rows.append({"dimension": dim, "value": val, "pre_dau": pre.mean(), "shock_dau": shock.mean(),
                         "change_pct": 100 * r["diff"] / pre.mean(),
                         "ci_low_pct": 100 * r["ci_low"] / pre.mean(), "ci_high_pct": 100 * r["ci_high"] / pre.mean()})
    return pd.DataFrame(rows)


def indexed_series(con, base_start, base_end, start, end):
    """DAU 与市场指数都换算成"基期均值 = 100"，画在同一个纵轴上（不用双纵轴，见 dataviz 规范）。"""
    act = daily_activity(con)
    base = act[(act["d"] >= base_start) & (act["d"] <= base_end)]
    out = act[(act["d"] >= start) & (act["d"] <= end)][["d", "crypto_index", "dau"]].copy()
    out["index_100"] = 100 * out["crypto_index"] / base["crypto_index"].mean()
    out["dau_100"] = 100 * out["dau"] / base["dau"].mean()
    return out


def breadth_summary(seg_change, gt2_cells, shock_cells=None):
    """两类事件的"普遍性"对比：显著下降的分组占比。

    - market_shock_week：大跌周 DAU，按系统/版本/渠道/注册方式/地区拆的 14 个分组；
    - market_shock_week_cells：大跌周**同一指标、同四个格子**（新用户 D1/开始注册，系统 × 注册方式）——
      和版本事故逐项可比（like-for-like），避免"拿 DAU 和新用户 D1 比"的质疑；
    - app_release_incident：版本事故窗口，四个格子的新用户 D1/开始注册。
    """
    def row(event, metric, d, sig, col):
        return {"event": event, "metric": metric, "n_segments": len(d), "n_significant_drop": int(sig.sum()),
                "share_significant_drop": float(sig.mean()), "min_change": d[col].min(), "max_change": d[col].max()}

    rows = [row("market_shock_week", "DAU 变化 %", seg_change, seg_change["ci_high_pct"] < 0, "change_pct")]
    if shock_cells is not None:
        rows.append(row("market_shock_week_cells", "新用户 D1/开始注册 变化 pp", shock_cells,
                        shock_cells["significant_drop"], "change_pp"))
    rows.append(row("app_release_incident", "新用户 D1/开始注册 变化 pp", gt2_cells, gt2_cells["significant_drop"],
                    "change_pp"))
    return pd.DataFrame(rows)
