"""留存下降排查（GT2）："新用户 D1 掉了，怎么查？"——监控发现 → 逐层下钻 → 根因 → 影响人数。

背景：周会上发现新用户次日留存（D1）变差。要回答：从哪天开始？哪些人？哪个环节？
为什么？影响多大？标准的下钻顺序：
    整体 → 系统（iOS/Android）→ 注册方式（邮箱/手机号）→ App 版本 → 漏斗的哪一步 → 错误码
每一层都挑"损失的 D1 人数最多"的那个分支继续往下（损失 = 人数 × 比率下降，兼顾"降得多"和"人多"）。

口径：按"开始注册当天（UTC）"分 cohort；核心指标 = D1 活跃人数 / 开始注册人数（d1_per_start），
它同时包含"没注册成功"和"注册了但第二天没来"两种损失。D1 = 完成注册日的下一天有 app_open。
监控用"滞后基线"：今天 vs 14–42 天前（共 29 天）的合并比率，跳过最近两周，避免事故把基线一起拉低。
"""
import numpy as np
import pandas as pd

from src.analysis import experiment_stats as XS

SEGMENT = ["device_os", "signup_method"]
FUNNEL = [("register_start → otp_sent", "otp_requested", "started"),
          ("otp_sent → otp_verified", "otp_verified", "otp_requested"),
          ("otp_verified → register_complete", "registered", "otp_verified"),
          ("register_complete → D1 活跃", "d1_users", "registered")]

DAILY_SQL = """
WITH otp AS (
    SELECT user_id,
           MAX(CASE WHEN event_name = 'otp_sent' THEN 1 ELSE 0 END)     AS requested,
           MAX(CASE WHEN event_name = 'otp_verified' THEN 1 ELSE 0 END) AS verified,
           COUNT(CASE WHEN event_name = 'otp_sent' AND error_code IS NOT NULL THEN 1 END) AS failures
    FROM events WHERE event_name IN ('otp_sent', 'otp_verified') GROUP BY user_id
),
d1 AS (
    SELECT DISTINCT u.user_id FROM users u
    JOIN events e ON e.user_id = u.user_id AND e.event_name = 'app_open'
     AND CAST(e.event_ts AS DATE) = CAST(u.register_complete_ts AS DATE) + 1
    WHERE u.is_registered
)
SELECT CAST(u.register_ts AS DATE) AS signup_date, u.device_os, u.signup_method,
       u.app_version_at_signup AS app_version,
       COUNT(*)                                        AS started,
       SUM(COALESCE(o.requested, 0))                   AS otp_requested,
       SUM(COALESCE(o.verified, 0))                    AS otp_verified,
       SUM(CASE WHEN u.is_registered THEN 1 ELSE 0 END) AS registered,
       COUNT(d1.user_id)                               AS d1_users,
       SUM(CASE WHEN o.failures > 0 THEN 1 ELSE 0 END) AS users_otp_failed
FROM users u LEFT JOIN otp o USING (user_id) LEFT JOIN d1 USING (user_id)
WHERE CAST(u.register_ts AS DATE) < (SELECT MAX(CAST(event_ts AS DATE)) FROM events)  -- 最后一天看不到 D1
GROUP BY ALL ORDER BY ALL
"""

ERROR_SQL = """
SELECT CAST(u.register_ts AS DATE) AS signup_date, e.error_code, COUNT(*) AS failed_attempts
FROM events e JOIN users u USING (user_id)
WHERE e.event_name = 'otp_sent' AND e.error_code IS NOT NULL
  AND u.device_os = $os AND u.signup_method = $method
GROUP BY ALL
"""


def daily_signup_cohorts(con):
    """每天 × 系统 × 注册方式 × 注册时版本：开始注册、验证码、完成注册、D1 活跃的人数。"""
    df = con.execute(DAILY_SQL).df()
    df["signup_date"] = pd.to_datetime(df["signup_date"])
    counts = ["started", "otp_requested", "otp_verified", "registered", "d1_users", "users_otp_failed"]
    df[counts] = df[counts].astype("int64")      # DuckDB 的 SUM 返回大整数类型，转回普通整数
    return df


def monitor(daily, num, den, segment_cols=SEGMENT, z_alert=-3.0, min_n=50, lag=14, window=29):
    """每天、每个分组：今天的比率 vs 滞后基线（lag 到 lag+window−1 天前的合并比率），二项分布 z 值。

    alert = 样本量 ≥ min_n、基线至少 14 天、且 z ≤ z_alert（比基线低 3 个标准误以上，正常波动几乎不会到这里）。
    """
    g = daily.groupby(list(segment_cols) + ["signup_date"])[[num, den]].sum()
    out = []
    for seg, s in g.groupby(level=list(range(len(segment_cols)))):
        s = s.droplevel(list(range(len(segment_cols)))).asfreq("D", fill_value=0)   # 补齐没有数据的日期
        base_num = s[num].shift(lag).rolling(window, min_periods=14).sum()
        base_den = s[den].shift(lag).rolling(window, min_periods=14).sum()
        rate, base = s[num] / s[den], base_num / base_den
        z = (rate - base) / np.sqrt(base * (1 - base) / s[den])
        seg_name = " / ".join(seg) if isinstance(seg, tuple) else str(seg)
        out.append(pd.DataFrame({"signup_date": s.index, "segment": seg_name, "n": s[den].to_numpy(),
                                 "rate": rate.to_numpy(), "baseline": base.to_numpy(), "z": z.to_numpy()}))
    mon = pd.concat(out, ignore_index=True)
    mon["alert"] = (mon["n"] >= min_n) & mon["baseline"].notna() & (mon["z"] <= z_alert)
    return mon


def alert_runs(mon, max_gap_days=1):
    """把每个分组的告警日连成"事件段"（中间断 ≤ max_gap_days 天也算同一段），并统计同期有多少别的分组也在告警。"""
    rows, n_segments = [], mon["segment"].nunique()
    alerts = mon[mon["alert"]]
    alert_dates = alerts.groupby("signup_date")["segment"].nunique()
    for seg, a in alerts.groupby("segment"):
        dates = a["signup_date"].sort_values()
        run_id = (dates.diff().dt.days > max_gap_days + 1).cumsum()
        for _, d in dates.groupby(run_id):
            others = alert_dates.reindex(pd.date_range(d.min(), d.max())).fillna(0) - 1
            rows.append({"segment": seg, "start": d.min(), "end": d.max(), "n_alert_days": len(d),
                         "min_z": a.loc[a["signup_date"].isin(d), "z"].min(),
                         "other_segments_alerting_share": float(others.clip(lower=0).mean() / (n_segments - 1))})
    runs = pd.DataFrame(rows)
    if runs.empty:
        return runs
    # 同期一半以上的其他分组也在告警 = 普遍性冲击（像市场事件）；否则 = 局部问题（像版本 bug）
    runs["scope"] = np.where(runs["other_segments_alerting_share"] >= 0.5, "broad", "segment_specific")
    return runs.sort_values(["start", "segment"]).reset_index(drop=True)


def detect_incident(daily, min_alert_days=3):
    """用"注册完成率"（当天就能算，比 D1 早一天）找局部性事件段：告警天数最多的那一段。"""
    runs = alert_runs(monitor(daily, "registered", "started"))
    local = runs[(runs["scope"] == "segment_specific") & (runs["n_alert_days"] >= min_alert_days)]
    if local.empty:
        raise ValueError("没有检测到持续的局部异常")
    best = local.sort_values(["n_alert_days", "start"], ascending=[False, True]).iloc[0]
    os_, method = best["segment"].split(" / ")
    return {"start": best["start"], "end": best["end"], "device_os": os_, "signup_method": method,
            "n_alert_days": int(best["n_alert_days"]), "min_z": float(best["min_z"])}


def _periods(daily, start, end, baseline_days=14):
    """事故窗口 [start, end] 与基线（前后各 baseline_days 天，不含窗口本身）。"""
    d = daily["signup_date"]
    window = (d >= start) & (d <= end)
    pre = (d >= start - pd.Timedelta(days=baseline_days)) & (d < start)
    post = (d > end) & (d <= end + pd.Timedelta(days=baseline_days))
    return daily.assign(period=np.select([window, pre | post], ["window", "baseline"], "other"))


def compare_by(daily, inc, dim, filters=None, num="d1_users", den="started"):
    """在 filters 圈定的人群里，按 dim 拆开比较基线 vs 窗口的比率；lost = 窗口人数 × (基线 − 窗口)。"""
    d = _periods(daily, inc["start"], inc["end"])
    for col, val in (filters or {}).items():
        d = d[d[col] == val]
    g = d[d["period"] != "other"].groupby([dim, "period"])[[num, den]].sum().unstack("period")
    out = pd.DataFrame({"dimension": dim, "value": g.index,
                        "n_baseline": g[(den, "baseline")].to_numpy(), "n_window": g[(den, "window")].to_numpy(),
                        "rate_baseline": (g[(num, "baseline")] / g[(den, "baseline")]).to_numpy(),
                        "rate_window": (g[(num, "window")] / g[(den, "window")]).to_numpy()})
    out["change_pp"] = 100 * (out["rate_window"] - out["rate_baseline"])
    out["lost_users"] = out["n_window"] * (out["rate_baseline"] - out["rate_window"])
    return out.sort_values("lost_users", ascending=False).reset_index(drop=True)


def version_scan(daily, device_os, signup_method, min_started=200):
    """同一分组按"注册时版本"比较（全时段）：哪个版本的 D1/开始注册 明显偏低？再看同版本在另一个系统上是否正常。"""
    rows = []
    for os_ in daily["device_os"].unique():
        d = daily[(daily["device_os"] == os_) & (daily["signup_method"] == signup_method)]
        g = d.groupby("app_version")[["d1_users", "started"]].sum()
        g = g[g["started"] >= min_started]
        rows.append(pd.DataFrame({"device_os": os_, "signup_method": signup_method, "app_version": g.index,
                                  "started": g["started"].to_numpy(),
                                  "d1_per_start": (g["d1_users"] / g["started"]).to_numpy()}))
    out = pd.concat(rows, ignore_index=True)
    mine = out["device_os"] == device_os
    out["vs_other_versions_pp"] = np.nan
    for i in out.index[mine]:     # 和同一分组"其他版本"的合并比率比
        rest = daily[(daily["device_os"] == device_os) & (daily["signup_method"] == signup_method)
                     & (daily["app_version"] != out.at[i, "app_version"])]
        out.at[i, "vs_other_versions_pp"] = 100 * (out.at[i, "d1_per_start"]
                                                   - rest["d1_users"].sum() / rest["started"].sum())
    return out.sort_values(["device_os", "app_version"]).reset_index(drop=True)


def funnel_compare(daily, inc):
    """事故分组的注册漏斗逐步转化率：基线 vs 窗口。掉得最多的那一步就是出问题的环节。"""
    d = _periods(daily, inc["start"], inc["end"])
    d = d[(d["device_os"] == inc["device_os"]) & (d["signup_method"] == inc["signup_method"])]
    g = d[d["period"] != "other"].groupby("period")[["started", "otp_requested", "otp_verified",
                                                      "registered", "d1_users"]].sum()
    rows = [{"step": name, "rate_baseline": g.at["baseline", n] / g.at["baseline", m],
             "rate_window": g.at["window", n] / g.at["window", m]} for name, n, m in FUNNEL]
    out = pd.DataFrame(rows)
    out["change_pp"] = 100 * (out["rate_window"] - out["rate_baseline"])
    return out


def error_code_shift(con, daily, inc):
    """事故分组里失败的验证码尝试按错误码拆开：每 100 个开始注册的人对应多少次失败，基线 vs 窗口。"""
    err = con.execute(ERROR_SQL, {"os": inc["device_os"], "method": inc["signup_method"]}).df()
    err["signup_date"] = pd.to_datetime(err["signup_date"])
    started = _periods(daily, inc["start"], inc["end"])
    started = started[(started["device_os"] == inc["device_os"])
                      & (started["signup_method"] == inc["signup_method"])].groupby("period")["started"].sum()
    err = _periods(err, inc["start"], inc["end"])
    g = err[err["period"] != "other"].pivot_table(index="error_code", columns="period", values="failed_attempts",
                                                  aggfunc="sum", fill_value=0)
    out = pd.DataFrame({"error_code": g.index,
                        "per_100_started_baseline": (100 * g["baseline"] / started["baseline"]).to_numpy(),
                        "per_100_started_window": (100 * g["window"] / started["window"]).to_numpy()})
    out["increase"] = out["per_100_started_window"] - out["per_100_started_baseline"]
    return out.sort_values("increase", ascending=False).reset_index(drop=True)


def root_cause(con, daily, inc):
    """把整条下钻链路跑一遍，返回每一层挑出来的答案（给测试和 notebook 的小结用）。"""
    os_ = compare_by(daily, inc, "device_os").iloc[0]["value"]
    method = compare_by(daily, inc, "signup_method", {"device_os": os_}).iloc[0]["value"]
    versions = version_scan(daily, os_, method)
    mine = versions[versions["device_os"] == os_]
    version = mine.loc[mine["vs_other_versions_pp"].idxmin(), "app_version"]
    step = funnel_compare(daily, inc).sort_values("change_pp").iloc[0]["step"]
    code = error_code_shift(con, daily, inc).iloc[0]["error_code"]
    return {"device_os": os_, "signup_method": method, "app_version": version, "funnel_step": step,
            "error_code": code}


def impact(daily, inc, alpha=0.05):
    """影响量化（反事实基线 = 同一分组事故前后各 14 天的水平）：受影响人数、少注册的人、少了多少 D1 活跃用户。"""
    seg = (daily["device_os"] == inc["device_os"]) & (daily["signup_method"] == inc["signup_method"])
    d = _periods(daily, inc["start"], inc["end"])
    s = d[seg].groupby("period")[["started", "registered", "d1_users", "users_otp_failed"]].sum()
    o = d[~seg].groupby("period")[["started", "d1_users"]].sum()
    b, w = s.loc["baseline"], s.loc["window"]
    r = XS.two_prop_ztest(int(b["d1_users"]), int(b["started"]), int(w["d1_users"]), int(w["started"]), alpha)
    others_drop = o.at["baseline", "d1_users"] / o.at["baseline", "started"] - o.at["window", "d1_users"] / o.at["window", "started"]
    lost_reg = w["started"] * b["registered"] / b["started"] - w["registered"]
    rows = [("window_days", (inc["end"] - inc["start"]).days + 1, "天", "告警段长度（含首尾）"),
            ("affected_started", w["started"], "人", "窗口内该分组开始注册的人（都暴露在 bug 下）"),
            ("users_with_otp_failure", w["users_otp_failed"], "人", "窗口内至少失败过一次验证码的人"),
            ("completion_rate_baseline", b["registered"] / b["started"], "比例", "前后各 14 天"),
            ("completion_rate_window", w["registered"] / w["started"], "比例", "事故窗口"),
            ("d1_per_registered_baseline", b["d1_users"] / b["registered"], "比例", "注册成功者的 D1"),
            ("d1_per_registered_window", w["d1_users"] / w["registered"], "比例", "注册成功者的 D1"),
            ("d1_per_start_baseline", r["p_t"], "比例", "D1 活跃 / 开始注册"),
            ("d1_per_start_window", r["p_c"], "比例", "D1 活跃 / 开始注册"),
            ("lost_registrations", lost_reg, "人", "按基线完成率应注册 − 实际注册"),
            ("lost_d1_users", w["started"] * r["diff"], "人", "按基线 D1/开始注册 应有 − 实际"),
            ("lost_d1_users_ci_low", w["started"] * r["ci_low"], "人", "95% CI 下限"),
            ("lost_d1_users_ci_high", w["started"] * r["ci_high"], "人", "95% CI 上限"),
            ("lost_d1_users_did", w["started"] * (r["diff"] - others_drop), "人",
             "双重差分：再扣掉其他分组同期的变化（排除季节/大盘因素）"),
            ("others_d1_per_start_change_pp", -100 * others_drop, "pp", "其他分组同期变化（对照）")]
    return pd.DataFrame(rows, columns=["metric", "value", "unit", "note"])


def cells_table(daily, inc, alpha=0.05):
    """四个"系统 × 注册方式"格子各自的 D1/开始注册 变化（窗口 − 基线）和 95% CI：只有一个格子显著下降 = 局部问题。"""
    d = daily.assign(segment=daily["device_os"] + " / " + daily["signup_method"])
    out = compare_by(d, inc, "segment").sort_values("value").reset_index(drop=True)
    tests = [XS.two_prop_ztest(round(r.rate_window * r.n_window), r.n_window,
                               round(r.rate_baseline * r.n_baseline), r.n_baseline, alpha)
             for r in out.itertuples()]
    out["ci_low_pp"] = [100 * t["ci_low"] for t in tests]
    out["ci_high_pp"] = [100 * t["ci_high"] for t in tests]
    out["significant_drop"] = out["ci_high_pp"] < 0
    return out
