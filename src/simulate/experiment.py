"""召回实验（GT5）：对已流失用户随机发"跨链手续费减免券"，看 14 天内回流有没有提升。

背景：召回要花钱（券按实际核销计成本），只有"真的因为券才回来"的增量才值得付费。
设计：
- 入组：2026-05-15 00:00 UTC 时已注册、且之前连续 21 个自然日没有 app_open 的用户（流失口径，见 gt）。
- 分层：按分组前累计充值金额分 high (≥$200) / mid ($20–200) / low (<$20)。
- 随机：每人独立 50/50 抛硬币（可以做 SRM 检查）。实验组收到推送 + 跨链服务费减免券，对照组什么都不收到。
- 券的口径：14 天有效期内第一笔成功跨链的服务费最多减 $5。transactions.fee_usd 仍记原价，
  抵扣额记在 transactions.coupon_discount_usd；活动真实成本 = Σ coupon_discount_usd（没用的券不花钱）。
- 真实效应：高/中价值层回流 logit +TREAT_LOGIT（≈ +5pp），低价值层 0（他们本来就不跨链，券没吸引力）。
- 标准答案 true_uplift_pp 用"同一批随机数的反事实模拟"算：所有入组者都发券 vs 都不发，逐人相减再平均。
"""
import numpy as np
import pandas as pd

from config import CHURN_INACTIVE_DAYS, EXP_WINDOW_DAYS, EXPERIMENT_ID
from src.simulate import params as P

TIER_NAMES = [name for name, _ in P.VALUE_TIER_RULE]               # high, mid, low
TREAT_LOGIT_ARR = np.array([P.TREAT_LOGIT[t] for t in TIER_NAMES])
REDEEM_P_ARR = np.array([P.REDEEM_P[t] for t in TIER_NAMES])


def value_tier(lifetime_dep):
    high, mid = P.VALUE_TIER_RULE[0][1], P.VALUE_TIER_RULE[1][1]
    return np.where(lifetime_dep >= high, 0, np.where(lifetime_dep >= mid, 1, 2)).astype(np.int8)


def assign(d, st, ctx):
    """在分组日 0 点：找出已流失用户，按价值分层，抛硬币分组。"""
    eligible = (ctx.registered & (ctx.reg_day <= d - 1)
                & (st.last_active <= d - 1 - CHURN_INACTIVE_DAYS))
    coin = np.random.default_rng([ctx.seed, 99]).random(len(eligible))
    st.exp_group[eligible] = (coin[eligible] < 0.5).astype(np.int8)
    st.value_tier[eligible] = value_tier(st.lifetime_dep[eligible])


def in_window(d, ctx):
    return ctx.d_assign >= 0 and ctx.d_assign <= d < ctx.d_assign + EXP_WINDOW_DAYS


def treated_now(d, ids, st, ctx, mode):
    """mode：factual = 按真实分组；none = 谁都不发（反事实）；all = 所有入组者都发（反事实）。"""
    if mode == "none" or not in_window(d, ctx):
        return np.zeros(len(ids), bool)
    g = st.exp_group[ids]
    return g == 1 if mode == "factual" else g >= 0


def treatment_logit(d, ids, st, ctx, mode):
    treated = treated_now(d, ids, st, ctx, mode)
    return np.where(treated, TREAT_LOGIT_ARR[st.value_tier[ids]], 0.0)


def build_exp_assignment(u, st, ctx, to_timestamp):
    m = np.flatnonzero(st.exp_group >= 0)
    treat = st.exp_group[m] == 1
    redeemed = to_timestamp(np.nan_to_num(st.redeemed_t[m]))
    return pd.DataFrame({
        "user_id": u["user_id"].to_numpy()[m],
        "experiment_id": pd.Series([EXPERIMENT_ID] * len(m), dtype="str"),
        "exp_group": pd.Series(np.where(treat, "treatment", "control"), dtype="str"),
        "assigned_ts": to_timestamp(np.full(len(m), float(ctx.d_assign))),
        "value_tier": pd.Series(np.array(TIER_NAMES)[st.value_tier[m]], dtype="str"),
        "coupon_value_usd": np.where(treat, P.COUPON_VALUE_USD, 0.0),
        "coupon_redeemed_ts": np.where(np.isnan(st.redeemed_t[m]), np.datetime64("NaT", "us"),
                                       redeemed).astype("datetime64[us]"),
    })


def experiment_push(st, ctx):
    """实验组在分组时刻收到一条召回推送。"""
    users = np.flatnonzero(st.exp_group == 1)
    return {"user": users, "sec": np.full(len(users), ctx.d_assign * 86400, np.int64)}


def experiment_truth(st, ret_none, ret_all):
    """gt.experiment_truth：每层的设计效应、反事实真实效应（SATE）以及实际观测到的两组回流率。"""
    rows = []
    for code, tier in enumerate(TIER_NAMES):
        m = st.value_tier == code
        ctrl, trt = m & (st.exp_group == 0), m & (st.exp_group == 1)
        rows.append({
            "experiment_id": EXPERIMENT_ID, "value_tier": tier,
            "designed_uplift_pp": P.DESIGNED_UPLIFT_PP[tier],
            "true_uplift_pp": round(100 * float(np.mean(ret_all[m].astype(float) - ret_none[m])), 3)
            if m.any() else np.nan,
            "treat_logit": P.TREAT_LOGIT[tier],
            "n_users": int(m.sum()), "n_control": int(ctrl.sum()), "n_treatment": int(trt.sum()),
            "control_return_rate": float(st.exp_ret[ctrl].mean()) if ctrl.any() else np.nan,
            "treatment_return_rate": float(st.exp_ret[trt].mean()) if trt.any() else np.nan,
            "redeem_rate_treatment": float(np.isfinite(st.redeemed_t[trt]).mean()) if trt.any() else np.nan,
            "redeem_rate_among_returners": (float(np.isfinite(st.redeemed_t[trt & st.exp_ret]).mean())
                                            if (trt & st.exp_ret).any() else np.nan),
            "total_coupon_cost_usd": round(float(st.coupon_cost[trt].sum()), 2),
            "coupon_value_usd": P.COUPON_VALUE_USD,
            "coupon_rule": "有效期 14 天内第一笔成功跨链，服务费最多减 $5；成本 = 实际抵扣额",
            "churn_rule": f"分组前连续 {CHURN_INACTIVE_DAYS} 个自然日无 app_open（且已注册）",
            "return_rule": f"分组后 {EXP_WINDOW_DAYS} 天内（[assigned_ts, +{EXP_WINDOW_DAYS}d)）有 app_open",
            "tier_rule": "分组前累计成功充值：high ≥ $200，mid $20–200，low < $20",
        })
    return pd.DataFrame(rows)
