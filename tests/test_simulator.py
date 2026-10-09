"""模拟器测试：确定性、表结构、行业基准、预埋 ground truth 信号是否真的出现在数据里。"""
import pandas as pd
import pytest
from scipy import stats

from config import SEED
from src.simulate.generate import generate

# ---------- 表结构契约（后续任务依赖这些列名：可以加列，不能改名） ----------
EXPECTED_COLUMNS = {
    "users": {
        "user_id": "int", "register_ts": "datetime", "signup_method": "str", "channel": "str",
        "country_tier": "str", "device_os": "str", "app_version_at_signup": "str",
        "acquisition_cost_usd": "float",
    },
    "events": {
        "event_id": "int", "user_id": "int", "event_ts": "datetime", "event_name": "str",
        "app_version": "str", "device_os": "str", "session_id": "float_or_int", "error_code": "str",
    },
    "transactions": {
        "tx_id": "int", "user_id": "int", "tx_ts": "datetime", "tx_type": "str", "chain": "str",
        "token": "str", "amount_usd": "float", "fee_usd": "float", "gas_sponsored": "bool",
        "status": "str", "fail_reason": "str", "gas_usd": "float", "coupon_discount_usd": "float",
    },
    "app_releases": {"version": "str", "device_os": "str", "release_ts": "datetime", "notes": "str"},
    "market_index_daily": {"date": "datetime", "crypto_index": "float"},
    "exp_assignment": {
        "user_id": "int", "experiment_id": "str", "exp_group": "str", "assigned_ts": "datetime",
        "value_tier": "str", "coupon_value_usd": "float", "coupon_redeemed_ts": "datetime",
    },
}
ALLOWED_VALUES = {
    ("users", "signup_method"): {"email", "phone"},
    ("users", "channel"): {"organic", "app_store_search", "paid_social", "kol", "referral",
                           "airdrop_campaign"},
    ("users", "country_tier"): {"T1", "T2", "T3"},
    ("users", "device_os"): {"iOS", "Android"},
    ("events", "event_name"): {
        "register_start", "otp_sent", "otp_verified", "register_complete", "app_open",
        "wallet_created", "biometric_enabled", "backup_completed", "deposit", "transfer_out",
        "swap", "bridge", "connect_dapp", "earn_subscribe", "withdraw", "push_received",
        "push_clicked"},
    ("transactions", "tx_type"): {"deposit", "withdraw", "transfer_out", "swap", "bridge",
                                  "earn_subscribe", "earn_redeem"},
    ("transactions", "status"): {"success", "failed"},
    ("exp_assignment", "exp_group"): {"control", "treatment"},
    ("exp_assignment", "value_tier"): {"high", "mid", "low"},
}
CHECKERS = {
    "int": pd.api.types.is_integer_dtype,
    "float": pd.api.types.is_float_dtype,
    "float_or_int": pd.api.types.is_numeric_dtype,  # session_id 允许 NULL（push_received 不属于会话）
    "bool": pd.api.types.is_bool_dtype,
    "datetime": pd.api.types.is_datetime64_any_dtype,
    "str": lambda s: pd.api.types.is_string_dtype(s) or pd.api.types.is_object_dtype(s),
}


# ---------- 测试里用到的口径（与 docs/data_dictionary.md 一致） ----------
def day_n_retention(main, n):
    """Dn 留存：已完成注册的用户中，注册后第 n 个自然日（UTC）有 app_open 的比例。
    只统计到数据结束日仍能观察满 n 天的注册队列。"""
    users = main["users"]
    reg = users[users["is_registered"]]
    end_day = main["market_index_daily"]["date"].max()
    reg = reg[reg["register_ts"].dt.normalize() + pd.Timedelta(days=n) <= end_day]
    ev = main["events"]
    opens = ev.loc[ev["event_name"] == "app_open", ["user_id", "event_ts"]]
    opens = opens.merge(reg[["user_id", "register_ts"]], on="user_id")
    day_diff = (opens["event_ts"].dt.normalize() - opens["register_ts"].dt.normalize()).dt.days
    retained = opens.loc[day_diff == n, "user_id"].unique()
    return reg["user_id"].isin(retained).mean(), reg


def first_deposit_rate(main, within_days=30):
    users = main["users"]
    reg = users[users["is_registered"]]
    end_ts = main["market_index_daily"]["date"].max() + pd.Timedelta(days=1)
    reg = reg[reg["register_ts"] + pd.Timedelta(days=within_days) <= end_ts]
    tx = main["transactions"]
    dep = tx[(tx["tx_type"] == "deposit") & (tx["status"] == "success")]
    dep = dep.merge(reg[["user_id", "register_ts"]], on="user_id")
    ok = dep.loc[dep["tx_ts"] - dep["register_ts"] <= pd.Timedelta(days=within_days), "user_id"]
    return reg["user_id"].isin(ok.unique()).mean()


# ---------- 测试 ----------
def test_deterministic():
    a = generate(n_signups=2_000, n_days=30, seed=SEED)
    b = generate(n_signups=2_000, n_days=30, seed=SEED)
    for part in ("main", "gt"):
        assert a[part].keys() == b[part].keys()
        for name in a[part]:
            pd.testing.assert_frame_equal(a[part][name], b[part][name], obj=f"{part}.{name}")


def test_schema(small_data):
    main = small_data["main"]
    for table, cols in EXPECTED_COLUMNS.items():
        df = main[table]
        assert len(df) > 0, f"{table} 为空"
        for col, kind in cols.items():
            assert col in df.columns, f"{table}.{col} 缺失"
            assert CHECKERS[kind](df[col]), f"{table}.{col} 类型应为 {kind}，实际 {df[col].dtype}"
    for (table, col), allowed in ALLOWED_VALUES.items():
        values = set(main[table][col].dropna().unique())
        assert values <= allowed, f"{table}.{col} 出现非法取值 {values - allowed}"
    # 主键唯一
    for table, pk in [("users", "user_id"), ("events", "event_id"), ("transactions", "tx_id")]:
        assert main[table][pk].is_unique, f"{table}.{pk} 不唯一"
    # 事件时间 ≥ 注册时间；交易的 user_id 必须在 users 中
    users = main["users"].set_index("user_id")
    ev = main["events"]
    assert ev["user_id"].isin(users.index).all()
    assert (ev["event_ts"].values >= users.loc[ev["user_id"], "register_ts"].values).all()
    tx = main["transactions"]
    assert tx["user_id"].isin(users.index).all()
    assert (tx["tx_ts"].values >= users.loc[tx["user_id"], "register_ts"].values).all()
    # 只有完成注册的用户才会有交易
    assert users.loc[tx["user_id"].unique(), "is_registered"].all()
    # 市场指数每天一行
    assert main["market_index_daily"]["date"].is_unique
    assert_in_sim_range(main)


def assert_in_sim_range(main):
    """所有事件、交易都落在模拟期内 [2026-01-01, 2026-07-01)。"""
    lo, hi = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-07-01")
    for table, col in [("events", "event_ts"), ("transactions", "tx_ts")]:
        ts = main[table][col]
        assert ts.min() >= lo and ts.max() < hi, f"{table}.{col} 超出模拟期：{ts.min()} ~ {ts.max()}"


def test_gt_tables_present(small_data):
    gt = small_data["gt"]
    required = {
        "user_labels": {"user_id", "archetype", "aha_completed_72h", "is_incident_affected"},
        "incidents": {"incident_id", "gt_id", "start_ts", "end_ts"},
        "experiment_truth": {"value_tier", "true_uplift_pp", "total_coupon_cost_usd",
                             "redeem_rate_among_returners"},
        "channel_truth": {"channel", "cac_per_registered_usd", "fee_rev_90d_per_registered_usd",
                          "ltv90_to_cac"},
        "churn_drivers": {"driver", "logit_effect"},
        "aha_effect": {"naive_gap_pp", "causal_att_pp", "selection_pp"},
    }
    for name, cols in required.items():
        assert name in gt, f"gt.{name} 缺失"
        assert cols <= set(gt[name].columns), f"gt.{name} 缺列 {cols - set(gt[name].columns)}"
    assert set(gt["user_labels"]["user_id"]) == set(small_data["main"]["users"]["user_id"])


@pytest.mark.slow
def test_benchmarks(full_data):
    main = full_data["main"]
    d1, _ = day_n_retention(main, 1)
    d30, _ = day_n_retention(main, 30)
    dep = first_deposit_rate(main, 30)
    print(f"D1={d1:.3f} D30={d30:.3f} reg→first deposit(30d)={dep:.3f} events={len(main['events'])}")
    assert 0.25 <= d1 <= 0.40
    assert 0.05 <= d30 <= 0.12
    assert 0.20 <= dep <= 0.40
    assert 3_000_000 <= len(main["events"]) <= 6_000_000
    assert 55_000 <= main["users"]["is_registered"].sum() <= 65_000
    assert_in_sim_range(main)


@pytest.mark.slow
def test_gt_signals_present(full_data):
    main, gt = full_data["main"], full_data["gt"]
    users, ev = main["users"], main["events"]
    # --- GT2：事故窗口内 Android + phone 的 OTP 验证通过率明显低于其他组 ---
    inc = gt["incidents"].set_index("gt_id").loc["GT2"]
    in_win = users[(users["register_ts"] >= inc["start_ts"]) & (users["register_ts"] < inc["end_ts"])]
    otp = ev[ev["event_name"].isin(["otp_sent", "otp_verified"])].merge(
        in_win[["user_id", "device_os", "signup_method"]], on="user_id", suffixes=("_ev", ""))
    counts = otp.groupby(["device_os", "signup_method", "event_name"]).size().unstack()
    ratio = counts["otp_verified"] / counts["otp_sent"]
    affected = ratio.loc[("Android", "phone")]
    others = ratio.drop(index=("Android", "phone"))
    print("GT2 otp_verified/otp_sent:\n", ratio)
    assert affected < others.min() - 0.15
    # --- GT3：airdrop 注册量最大、付费渠道里 CAC 最低、D30 最低；kol 质量高于整体 ---
    d30_all, reg = day_n_retention(main, 30)
    opens = ev[ev["event_name"] == "app_open"].merge(reg[["user_id", "register_ts", "channel"]])
    day_diff = (opens["event_ts"].dt.normalize() - opens["register_ts"].dt.normalize()).dt.days
    kept = set(opens.loc[day_diff == 30, "user_id"])
    d30_by_ch = reg.assign(k=reg["user_id"].isin(kept)).groupby("channel")["k"].mean()
    print("D30 by channel:\n", d30_by_ch)
    assert d30_by_ch.idxmin() == "airdrop_campaign"
    assert d30_by_ch["kol"] > d30_all
    assert users["channel"].value_counts().idxmax() == "airdrop_campaign"
    cac = users[users["channel"] != "organic"].groupby("channel")["acquisition_cost_usd"].mean()
    assert cac.idxmin() == "airdrop_campaign"
    # --- GT1：aha 用户 D30 更高，且 gt 里把差距拆成了因果 + 选择两部分 ---
    aha = gt["aha_effect"].set_index("metric").loc["d30"]
    assert aha["causal_att_pp"] > 0 and aha["selection_pp"] > 0
    assert aha["naive_gap_pp"] > aha["causal_att_pp"]
    # --- GT5：中高价值层真实提升约 +5pp，低价值层约 0 ---
    truth = gt["experiment_truth"].set_index("value_tier")["true_uplift_pp"]
    assert 3.0 <= truth["high"] <= 7.0 and 3.0 <= truth["mid"] <= 7.0
    assert abs(truth["low"]) <= 1.5
    # --- GT6：币价大跌周在指数里可见，且活跃下降、提现上升 ---
    crash = gt["incidents"].set_index("gt_id").loc["GT6"]
    mkt = main["market_index_daily"].set_index("date")["crypto_index"]
    weekly_ret = mkt / mkt.shift(7) - 1
    assert crash["start_ts"] <= weekly_ret.idxmin() <= crash["end_ts"] + pd.Timedelta(days=1)
    impact = gt["incident_impact"]
    gt6 = impact[impact["incident_id"] == crash["incident_id"]].set_index("metric")
    assert gt6.loc["dau", "diff_pct"] < 0
    assert gt6.loc["withdraw_tx_per_dau", "diff_pct"] > 0
    assert gt6.loc["deposit_tx_per_dau", "diff_pct"] < 0


@pytest.mark.slow
def test_experiment_design(full_data):
    main = full_data["main"]
    exp, users, ev = main["exp_assignment"], main["users"], main["events"]
    assert exp["user_id"].is_unique and exp["experiment_id"].nunique() == 1
    # 50/50 随机分组，且没有样本比例失衡（SRM）
    n_t = (exp["exp_group"] == "treatment").sum()
    assert stats.binomtest(n_t, len(exp), 0.5).pvalue > 0.001
    # 入组规则：已注册，且分组前 21 天内没有 app_open
    assigned = exp["assigned_ts"].iloc[0]
    assert users.set_index("user_id").loc[exp["user_id"], "is_registered"].all()
    recent = ev[(ev["event_name"] == "app_open") & (ev["event_ts"] < assigned)
                & (ev["event_ts"] >= assigned - pd.Timedelta(days=21))]
    assert not exp["user_id"].isin(recent["user_id"]).any()
    # 14 天观察期在 6 月 30 日前结束
    assert assigned + pd.Timedelta(days=14) <= pd.Timestamp("2026-07-01")
    ctrl, trt = exp[exp["exp_group"] == "control"], exp[exp["exp_group"] == "treatment"]
    assert (ctrl["coupon_value_usd"] == 0).all() and ctrl["coupon_redeemed_ts"].isna().all()
    assert (trt["coupon_value_usd"] > 0).all()
    red = trt["coupon_redeemed_ts"].dropna()
    assert len(red) > 0 and (red >= assigned).all() and (red < assigned + pd.Timedelta(days=14)).all()
    # 功效：高/中价值层每组样本量足以在 80% 功效下检测 +5pp
    returned = ev[(ev["event_name"] == "app_open") & (ev["event_ts"] >= assigned)
                  & (ev["event_ts"] < assigned + pd.Timedelta(days=14))]["user_id"].unique()
    exp = exp.assign(ret=exp["user_id"].isin(returned))
    for tier in ("high", "mid"):
        sub = exp[exp["value_tier"] == tier]
        p0 = sub.loc[sub["exp_group"] == "control", "ret"].mean()
        p1 = p0 + 0.05
        z = stats.norm.ppf(0.975) + stats.norm.ppf(0.8)
        n_req = z**2 * (p0 * (1 - p0) + p1 * (1 - p1)) / 0.05**2
        assert sub["exp_group"].value_counts().min() >= n_req, f"{tier} 层样本不足"
