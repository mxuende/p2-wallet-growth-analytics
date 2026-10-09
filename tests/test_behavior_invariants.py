"""行为不变量测试：时间顺序、记账口径、信息泄漏、日内节律。

背景：这些是"数据看起来像真的"之外的硬约束 —— 没有钱包就不可能备份、
券的折扣要能和活动成本对上账、推送不能用到未来信息、会话要有当地的晚高峰。
任何一条被破坏，下游分析都会得出看似合理、实则由数据缺陷造成的结论。
"""
import pandas as pd
import pytest

from src.simulate import params as P


def test_onboarding_never_precedes_wallet(small_data):
    """生物识别、恢复备份都是针对钱包的设置：不可能早于 wallet_created，也不可能没有钱包就做。"""
    ev = small_data["main"]["events"]
    first = ev.groupby(["user_id", "event_name"])["event_ts"].min().unstack()
    for step in ("biometric_enabled", "backup_completed"):
        done = first[first[step].notna()]
        assert done["wallet_created"].notna().all(), f"有人没建钱包就 {step}"
        assert (done[step] >= done["wallet_created"]).all(), f"{step} 早于 wallet_created"


@pytest.mark.slow
def test_coupon_discount_accounting(full_data):
    """券 = 跨链服务费减免（上限 $5）：只出现在实验组用户核销的那一笔成功跨链上，
    且总额等于 gt.experiment_truth 里的活动真实成本。"""
    main, gt = full_data["main"], full_data["gt"]
    tx, exp = main["transactions"], main["exp_assignment"]
    disc = tx[tx["coupon_discount_usd"] > 0]
    assert len(disc) > 0
    assert (disc["tx_type"] == "bridge").all() and (disc["status"] == "success").all()
    assert (disc["coupon_discount_usd"] <= disc["fee_usd"] + 1e-9).all()
    assert (disc["coupon_discount_usd"] <= exp["coupon_value_usd"].max() + 1e-9).all()
    redeemed = exp.dropna(subset=["coupon_redeemed_ts"])
    assert (redeemed["exp_group"] == "treatment").all()
    matched = disc.merge(redeemed, on="user_id")
    assert len(matched) == len(disc) == len(redeemed), "每个核销用户恰好一笔抵扣交易"
    assert (matched["tx_ts"] == matched["coupon_redeemed_ts"]).all()
    total = gt["experiment_truth"]["total_coupon_cost_usd"].sum()
    assert abs(total - disc["coupon_discount_usd"].sum()) < 0.01


@pytest.mark.slow
def test_push_has_no_future_information(full_data):
    """推送只能依据"截至推送当天"的信息发送：App 还装着 = 推送日前 45 天内打开过 App。
    如果用模拟结束时的最后活跃日来判断，长期沉睡后会回来的人会提前收到推送（信息泄漏）。"""
    main = full_data["main"]
    ev = main["events"]
    assigned = main["exp_assignment"]["assigned_ts"].iloc[0]
    push = ev[(ev["event_name"] == "push_received") & (ev["event_ts"] != assigned)]
    opens = ev.loc[ev["event_name"] == "app_open", ["user_id", "event_ts"]]
    push = push.assign(day=push["event_ts"].dt.normalize()).sort_values("day")
    opens = opens.assign(open_day=opens["event_ts"].dt.normalize()).sort_values("open_day")
    last = pd.merge_asof(push[["user_id", "day"]], opens[["user_id", "open_day"]], left_on="day",
                         right_on="open_day", by="user_id", allow_exact_matches=False)
    gap = (last["day"] - last["open_day"]).dt.days
    assert gap.max() <= 45, f"有推送发给了推送日前 {gap.max()} 天都没打开过 App 的人"
    # 行为层面：快照时已沉睡 ≥60 天的人，会不会回来与快照前一周是否收到推送无关（都收不到）
    snap = pd.Timestamp("2026-05-01")
    last_open = opens[opens["event_ts"] < snap].groupby("user_id")["event_ts"].max()
    dormant = last_open[last_open <= snap - pd.Timedelta(days=60)].index
    pushed = push[(push["event_ts"] >= snap - pd.Timedelta(days=7)) & (push["event_ts"] < snap)]
    back = opens[(opens["event_ts"] >= snap) & (opens["event_ts"] < snap + pd.Timedelta(days=28))]
    df = pd.DataFrame({"pushed": dormant.isin(pushed["user_id"]), "back": dormant.isin(back["user_id"])})
    rates = df.groupby("back")["pushed"].mean()
    assert abs(rates.get(True, 0) - rates.get(False, 0)) <= 0.03, rates


def test_session_starts_follow_local_evening_peak(small_data):
    """会话开始时刻有日内节律：按各地区当地时间看，晚 19–22 点的会话明显多于凌晨 2–5 点。"""
    ev, users = small_data["main"]["events"], small_data["main"]["users"]
    opens = ev[ev["event_name"] == "app_open"].merge(users[["user_id", "country_tier"]], on="user_id")
    offset = opens["country_tier"].map(dict(zip(P.TIERS, P.TIER_UTC_OFFSET_H)))
    local_hour = (opens["event_ts"].dt.hour + offset) % 24
    evening, night = local_hour.between(19, 22).mean(), local_hour.between(2, 5).mean()
    assert evening > 2.5 * night, (evening, night)
