"""标准答案（ground truth）：只在"评估分析方法"时读取，分析过程中不许偷看。

背景：模拟数据的价值在于"知道真相"。这里把 6 个预埋问题的真实参数和真实效应写成表，
之后的分析（漏斗下钻、流失模型、实验分析……）得出的结论可以和它逐项对照，量化"方法找得准不准"。
"""
import numpy as np
import pandas as pd

from config import SIM_START
from src.simulate import params as P
from src.simulate.behavior import TRACK_AGES

W4 = len(TRACK_AGES)          # track 第 5 列：注册后第 28–34 天任意活跃


def _mean(x):
    """空数组返回 NaN（小规模测试数据可能覆盖不到某个时间窗），不触发警告。"""
    return float(np.mean(x)) if len(x) else float("nan")


def user_labels(u, signup, st, cf, ctx, to_timestamp):
    """gt.user_labels：每个用户的画像、受到的冲击、是否完成 aha，以及反事实结果。"""
    track = lambda s, j: s.track[:, j] if s is not None else np.zeros(len(u), bool)  # noqa: E731
    return pd.DataFrame({
        "user_id": u["user_id"].to_numpy(),
        "archetype": pd.Series(np.array(P.ARCHETYPES)[u["arch"]], dtype="str"),
        "latent_z": np.round(u["z"].to_numpy(), 4),
        "base_logit": np.round(u["base"].to_numpy(), 4),
        "is_registered": signup["registered"],
        "is_incident_affected": signup["affected"],
        "otp_failed_attempts": signup["otp_fail"].astype("int64"),
        "aha_completed_72h": st.aha_on,
        "aha_ts": np.where(st.aha_on, to_timestamp(np.nan_to_num(st.aha_t)), np.datetime64("NaT", "us"))
                  .astype("datetime64[us]"),
        "biometric_enabled": st.bio_on, "backup_completed": st.backup_on,
        "lifetime_deposit_usd": np.round(st.lifetime_dep, 2),
        "bridge_fail_count": st.n_bridge_fail.astype("int64"),
        "fee_shock_count": st.n_fee_shock.astype("int64"),
        "networth_shock_count": st.n_nw_shock.astype("int64"),
        "total_shock_logit": np.round(st.shock, 4),
        **{f"d{a}_active": st.track[:, j] for j, a in enumerate(TRACK_AGES)},
        "w4_active": st.track[:, W4],
        "d30_active_cf_no_aha": track(cf["no_aha"], 3),
        "d30_active_cf_no_behavior_effects": track(cf["no_effects"], 3),
        "exp_eligible": st.exp_group >= 0,
        "exp_return_if_control": cf["exp_none"].exp_ret if cf["exp_none"] is not None else False,
        "exp_return_if_treated": cf["exp_all"].exp_ret if cf["exp_all"] is not None else False,
    })


def aha_effect(st, cf, ctx):
    """GT1：把"aha 用户留存更高"的差距拆成 因果 + 选择偏差。

    F = 真实世界；C1 = 同一批随机数但 aha 加成为 0；C2 = aha/生物识别/持仓 加成都为 0。
    naive_gap   = F(aha) - F(非aha)                        ← 直接对比看到的差距
    causal_att  = F(aha) - C1(aha)                         ← aha 本身对完成者的因果效应
    bundle_att  = F(aha) - C2(aha)                         ← aha + 组成行为(生物识别、持仓) 的总因果
    selection   = naive_gap - causal_att                   ← 不是 aha 带来的部分（自选择 + 组成行为效应）
    pure_select = C2(aha) - C2(非aha)                       ← 行为完全无效时两组仍有的差距 = 纯自选择
    """
    pop = ctx.registered & (ctx.reg_day <= ctx.n_days - 35)       # 能观察满第 34 天的注册用户
    aha, non = pop & st.aha_on, pop & ~st.aha_on
    rows = []
    for metric, j in [("d30", 3), ("w4", W4)]:
        f, c1, c2 = st.track[:, j], cf["no_aha"].track[:, j], cf["no_effects"].track[:, j]
        pct = lambda m, y: 100 * _mean(y[m])  # noqa: E731
        naive = pct(aha, f) - pct(non, f)
        causal = pct(aha, f) - pct(aha, c1)
        rows.append({
            "metric": metric, "n_aha": int(aha.sum()), "n_non_aha": int(non.sum()),
            "aha_rate_pct": round(100 * aha.sum() / max(pop.sum(), 1), 3),
            "retention_aha_pct": round(pct(aha, f), 3), "retention_non_aha_pct": round(pct(non, f), 3),
            "naive_gap_pp": round(naive, 3), "causal_att_pp": round(causal, 3),
            "bundle_att_pp": round(pct(aha, f) - pct(aha, c2), 3),
            "selection_pp": round(naive - causal, 3),
            "pure_selection_pp": round(pct(aha, c2) - pct(non, c2), 3),
            "beta_aha_logit": P.BETA_AHA,
            "population": "注册日 ≤ 2026-05-27 的已注册用户（可观察满 34 天）",
        })
    return pd.DataFrame(rows)


def churn_drivers():
    """GT4：生成器里每个影响活跃概率的因素（logit 尺度）。负数 = 提高流失风险。

    注意：跨链失败、手续费冲击只会发生在"会跨链/交易的活跃用户"身上，直接比较会被活跃度混淆
    （看起来经历失败的人反而更不流失）；流失模型里要同时控制近期活跃天数、交易次数。"""
    rows = [
        ("bridge_failure", "GT4", P.SHOCK_BRIDGE_FAIL, "每次跨链失败（最多计 2 次），永久",
         "transactions: tx_type='bridge' AND status='failed'"),
        ("fee_shock", "GT4", P.SHOCK_FEE, "单笔 (fee_usd+gas_usd) ≥ 金额 3% 且 ≥ $1.5（最多 2 次），永久",
         "transactions: (fee_usd+gas_usd)/amount_usd"),
        ("inactivity_gap", "GT4", -P.KAPPA_GAP, "乘以 ln(距上次活跃天数)，每天都起作用",
         "events: 距上次 app_open 的天数"),
        ("biometric_not_enabled", "GT4", -P.BETA_BIO, "未开启生物识别（开启后 +0.35）",
         "events: biometric_enabled"),
        ("net_worth_decline", "GT4", P.SHOCK_NETWORTH, "14 天内净值跌 ≥30%（起点 ≥$20），30 天冷却，永久",
         "balance_daily.net_worth_usd（市场下跌或资金转出都会触发）"),
        ("holding_assets", "其他", P.BETA_HOLD, "净值 ≥ $50 时 +0.30", "balance_daily"),
        ("aha_completed", "GT1", P.BETA_AHA, "72h 内首充+生物识别+恢复备份，之后 +0.45", "events"),
        ("lifecycle_age", "其他", -P.GAMMA_AGE, "乘以 ln(1+注册天数)", "users.register_ts"),
        ("gt2_incident", "GT2", P.GT2_SHOCK, f"受影响注册用户；经历失败的再 {P.GT2_FAIL_EXTRA}，永久",
         "events: otp_sent.error_code"),
        ("market_crash_week", "GT6", P.CRASH_LOGIT, "仅大跌周当周（临时）", "market_index_daily"),
        ("weekend", "其他", P.WEEKEND_LOGIT, "周六、周日", "event_ts"),
        ("recall_coupon", "GT5", P.TREAT_LOGIT["high"],
         f"实验组 14 天窗口内：high +{P.TREAT_LOGIT['high']}，mid +{P.TREAT_LOGIT['mid']}，low 0",
         "exp_assignment"),
    ]
    return pd.DataFrame(rows, columns=["driver", "gt_id", "logit_effect", "applies_when",
                                       "observable_in"])


def _per_user(users, df, col):
    """把按 user_id 汇总的金额对齐回 users 的行序，没有记录的用户记 0。"""
    s = df.groupby("user_id")[col].sum()
    return users["user_id"].map(s).fillna(0.0).to_numpy()


def _ratio(num, den):
    return round(num / den, 3) if den > 0 else float("nan")


def channel_truth(users, st, tx, ctx):
    """GT3：渠道的设计参数 + 按同一口径算出的真实表现（D30、人均净充值、CAC、90 天手续费 LTV 代理）。

    为什么要加 LTV/CAC：只看"留存最差、净充值最低"会得出"空投渠道最差"，但空投的获客成本也最低。
    回报率 = 固定窗口内的净手续费收入 / 获客成本，它回答的是"每花 1 美元买量收回多少"，结论可能相反。
    净手续费 = fee_usd - coupon_discount_usd（只算成功交易），与 data_dictionary 的收入口径一致。
    """
    reg = users["is_registered"].to_numpy()
    obs30 = reg & (ctx.reg_day <= ctx.n_days - 31)
    obs90 = ctx.reg_day <= ctx.n_days - 91        # 4 月 1 日及以前注册的 cohort 才有完整 90 天可观测
    ok = tx[tx["status"] == "success"]
    flow = ok.assign(s=np.where(ok["tx_type"] == "deposit", ok["amount_usd"],
                                np.where(ok["tx_type"] == "withdraw", -ok["amount_usd"], 0.0)))
    net = _per_user(users, flow, "s")
    # 交易发生在注册后第几天：用整数日索引比较，避免时区/夏令时之类的歧义（全程 UTC）
    tx_day = ((ok["tx_ts"] - pd.Timestamp(SIM_START)).dt.days).to_numpy()
    age = tx_day - pd.Series(ctx.reg_day, index=users["user_id"]).reindex(ok["user_id"]).to_numpy()
    rev = ok.assign(r=ok["fee_usd"] - ok["coupon_discount_usd"])
    rev30 = _per_user(users, rev[age < 30], "r")
    rev90 = _per_user(users, rev[age < 90], "r")
    cac = users["acquisition_cost_usd"].to_numpy()
    rows = []
    for c, name in enumerate(P.CHANNELS):
        m = users["channel"].to_numpy() == name
        m90 = m & obs90
        cac_reg = _ratio(cac[m].sum(), (m & reg).sum())            # 买量成本摊到"完成注册"的人头上
        cac_reg90 = _ratio(cac[m90].sum(), (m90 & reg).sum())
        ltv90 = round(_mean(rev90[m90 & reg]), 3)
        rows.append({
            "channel": name, "cac_mean_param": P.CAC_MEAN[c],
            "hunter_share_param": P.ARCHETYPE_MIX[name][0],
            "signups": int(m.sum()), "registered": int((m & reg).sum()),
            "cac_mean_realized": round(_mean(users.loc[m, "acquisition_cost_usd"]), 3),
            "d30_retention_pct": round(100 * _mean(st.track[m & obs30, 3]), 3),
            "net_deposit_per_registered_usd": round(_mean(net[m & reg]), 2),
            "cac_per_registered_usd": cac_reg,
            "fee_rev_30d_per_registered_usd": round(_mean(rev30[m & obs30]), 3),
            "registered_90d_cohorts": int((m90 & reg).sum()),
            "cac_per_registered_90d_cohorts_usd": cac_reg90,
            "fee_rev_90d_per_registered_usd": ltv90,
            # organic 没有买量成本，比值无意义，记 NaN 而不是无穷大
            "ltv90_to_cac": _ratio(ltv90, cac_reg90) if cac_reg90 and cac_reg90 > 0 else float("nan"),
        })
    return pd.DataFrame(rows)


def incident_impact(incidents, users, signup, st, events, tx, ctx):
    """GT2 / GT6 的真实影响（按 gt 口径计算），diff_pct = 事故期相对基线的变化百分比。"""
    rows = []
    gt2 = incidents.set_index("gt_id").loc["GT2"]
    ts = users["register_ts"]
    in_win = ((ts >= gt2["start_ts"]) & (ts < gt2["end_ts"])).to_numpy()
    near = (((ts >= gt2["start_ts"] - pd.Timedelta(days=14)) & (ts < gt2["start_ts"]))
            | ((ts >= gt2["end_ts"]) & (ts < gt2["end_ts"] + pd.Timedelta(days=14)))).to_numpy()
    seg = ((users["device_os"] == "Android") & (users["signup_method"] == "phone")).to_numpy()
    reg = signup["registered"]
    for seg_name, s in [("Android+phone", seg), ("其他组合", ~seg)]:
        for metric, num, den in [
            ("otp_user_verify_rate", signup["otp_verified"], signup["otp_requested"]),
            ("register_completion_rate", reg, np.ones(len(reg), bool)),
            ("d1_retention", st.track[:, 0], reg),
        ]:
            base_m, inc_m = s & near & den, s & in_win & den
            rows.append((1, seg_name, metric, _mean(num[base_m]), _mean(num[inc_m])))
    gt6 = incidents.set_index("gt_id").loc["GT6"]
    opens = events[events["event_name"] == "app_open"]
    dau = opens.groupby(opens["event_ts"].dt.normalize())["user_id"].nunique()
    ok = tx[tx["status"] == "success"]
    by_day = ok.groupby([ok["tx_ts"].dt.normalize(), "tx_type"]).size().unstack(fill_value=0)
    crash = (dau.index >= gt6["start_ts"]) & (dau.index < gt6["end_ts"])
    base = (dau.index >= gt6["start_ts"] - pd.Timedelta(days=14)) & (dau.index < gt6["start_ts"])
    for metric, series in [("dau", dau),
                           ("deposit_tx_per_dau", by_day["deposit"].reindex(dau.index, fill_value=0) / dau),
                           ("withdraw_tx_per_dau", by_day["withdraw"].reindex(dau.index, fill_value=0) / dau)]:
        rows.append((2, "全体用户", metric, _mean(series[base]), _mean(series[crash])))
    df = pd.DataFrame(rows, columns=["incident_id", "segment", "metric", "baseline_value",
                                     "incident_value"])
    df["diff"] = df["incident_value"] - df["baseline_value"]
    df["diff_pct"] = 100 * df["diff"] / df["baseline_value"]
    return df
