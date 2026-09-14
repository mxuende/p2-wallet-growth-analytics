"""版本事故的"响应速度账"：告警规则多快能确认事故？早发现能挽回多少新用户？

背景：复盘时常说"要是早点发现就好了"，但"早"要落到具体规则上：
- 普通规则：同一格子累计 3 个告警日（z ≤ −3，允许中间断 1 天）才确认——单日告警可能是随机波动，
  每年几百次检查里本来就会有零星误报，所以不能一告警就回滚；
- 严重度快速通道：单日 z ≤ −6 立即确认——正态分布下单侧概率约 1e-9，正常波动几乎不可能到这里，
  可以直接呼叫值班、回滚，不必等 3 天。用全部历史检查一遍：事故之外有没有日子会触发（误报）。
"可挽回的损失" = 确认日**之后**每天少了的 D1 活跃新用户之和（假设确认后次日回滚/修复生效）。
每天的损失按当天人数算（开始注册 × 基线 D1/开始注册 − 实际 D1），不假设每天均匀——首日 10:00 才发版，损失偏小。
"""
import pandas as pd

from config import INCIDENT_FAST_PATH_Z, INCIDENT_MIN_ALERT_DAYS
from src.analysis.incident_drilldown import _periods


def daily_losses(daily, inc):
    """事故格子在窗口内每天少了多少 D1 活跃新用户。基线与 impact() 相同（同一格子前后各 14 天的合并比率），
    所以每天加起来正好等于 impact() 的 lost_d1_users。"""
    seg = daily[(daily["device_os"] == inc["device_os"]) & (daily["signup_method"] == inc["signup_method"])]
    d = _periods(seg, inc["start"], inc["end"])
    base = d[d["period"] == "baseline"]
    rate = base["d1_users"].sum() / base["started"].sum()
    w = d[d["period"] == "window"].groupby("signup_date")[["started", "d1_users"]].sum()
    return (w["started"] * rate - w["d1_users"]).rename("lost_d1_users")


def confirm_date(seg_mon, start, end, min_alert_days=INCIDENT_MIN_ALERT_DAYS, fast_z=None, max_gap_days=1):
    """在 [start, end] 内，规则最早在哪一天确认事故（当天的完成率当天就能算出来）。

    seg_mon：单个格子的每日监控（signup_date, alert, z）。fast_z 不为空时，单日 z ≤ fast_z 立即确认。
    普通规则：累计到第 min_alert_days 个告警日（中间断开超过 max_gap_days 天就重新计数，与 alert_runs 一致）。
    """
    m = seg_mon[(seg_mon["signup_date"] >= start) & (seg_mon["signup_date"] <= end)].sort_values("signup_date")
    count, last = 0, None
    for r in m.itertuples():
        if fast_z is not None and r.alert and r.z <= fast_z:
            return r.signup_date
        if r.alert:
            gap = (r.signup_date - last).days - 1 if last is not None else 0
            count = count + 1 if gap <= max_gap_days else 1
            last = r.signup_date
            if count >= min_alert_days:
                return r.signup_date
    return None


def avoidable(losses, confirmed):
    """确认日之后（不含确认日）每天的损失之和 = 回滚后可以避免的部分。"""
    if confirmed is None:
        return 0.0
    return float(losses[losses.index > confirmed].sum())


def response_scenarios(daily, mon, inc, min_alert_days=INCIDENT_MIN_ALERT_DAYS, fast_z=INCIDENT_FAST_PATH_Z):
    """两种告警规则：确认日、可避免的天数和 D1 损失，以及该规则在事故之外的历史误报次数。"""
    losses = daily_losses(daily, inc)
    target = f"{inc['device_os']} / {inc['signup_method']}"
    seg_mon = mon[mon["segment"] == target]
    eligible = mon[mon["n"].ge(50) & mon["baseline"].notna()]
    outside = ~((eligible["segment"] == target) & eligible["signup_date"].between(inc["start"], inc["end"]))
    window_days = (inc["end"] - inc["start"]).days + 1
    rows = []
    for rule, rule_cn, fz in [("three_alert_days", f"累计 {min_alert_days} 个告警日（z ≤ -3）", None),
                              ("fast_path", f"单日 z ≤ {fast_z:.0f} 立即确认", fast_z)]:
        confirmed = confirm_date(seg_mon, inc["start"], inc["end"], min_alert_days, fz)
        if fz is None:   # 历史误报：事故之外，告警日累计到 min_alert_days 的事件段数
            false_alarms = _three_day_false_alarms(eligible[outside], min_alert_days)
        else:            # 历史误报：事故之外，单日 z ≤ fast_z 的天数
            false_alarms = int((eligible.loc[outside, "z"] <= fz).sum())
        saved = avoidable(losses, confirmed)
        rows.append({"rule": rule, "rule_cn": rule_cn,
                     "confirm_date": confirmed.strftime("%Y-%m-%d") if confirmed is not None else None,
                     "confirm_day_of_incident": (confirmed - inc["start"]).days + 1 if confirmed is not None else None,
                     "window_days": window_days,
                     "avoidable_days": int((losses.index > confirmed).sum()) if confirmed is not None else 0,
                     "lost_d1_users_total": float(losses.sum()), "avoidable_lost_d1_users": saved,
                     "avoidable_share": saved / float(losses.sum()),
                     "false_alarms_outside_incident": false_alarms, "checks_outside_incident": int(outside.sum())})
    return pd.DataFrame(rows)


def _three_day_false_alarms(mon_outside, min_alert_days):
    """事故之外，每个格子里"累计到 min_alert_days 个告警日"的事件段数（中间断 ≤ 1 天算同一段）。"""
    n = 0
    for _, g in mon_outside[mon_outside["alert"]].groupby("segment"):
        dates = g["signup_date"].sort_values()
        run_id = (dates.diff().dt.days > 2).cumsum()
        n += int((dates.groupby(run_id).size() >= min_alert_days).sum())
    return n
