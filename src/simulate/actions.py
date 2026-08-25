"""活跃用户当天"做了什么"：引导行为（生物识别、恢复备份、连接 dApp）和资金行为（充值、兑换、跨链……）。

背景：
- GT1 激活：生物识别 / 备份 / 首充的完成概率都随个人投入度 z 上升（选择偏差），
  三件事在注册 72 小时内都完成 → aha_on，之后活跃概率真的提高 BETA_AHA（因果部分）。
- GT4 流失驱动：跨链失败、手续费冲击在这里发生，并永久降低投入度（每类最多计 2 次）。
- GT5 召回：券 = 跨链服务费减免（上限 $5）。实验组用户在 14 天有效期内的第一笔成功跨链自动用券；
  另外回流的活跃日里，以 REDEEM_P 的概率"专门为了用券"去跨链（余额不够会先充值）。
所有计算都是对"当天活跃的用户"这一批数组做的，一次处理一类行为。
"""
import numpy as np

from src.simulate import params as P
from src.simulate.experiment import REDEEM_P_ARR
from src.simulate.transactions import draw_tx, is_fee_shock

SEC = 1 / 86400
TX_WITH_EVENT = {"deposit", "swap", "bridge", "earn_subscribe", "transfer_out", "withdraw"}


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def _pick(u, n_tot):
    """在用户当天的 n_tot 个会话里随机挑一个。"""
    return np.minimum((u * n_tot).astype(int), n_tot - 1)


def _offset(u):
    return (30 + 240 * u) * SEC        # 会话内两步操作间隔 30 秒 ~ 4.5 分钟


def _clip(t, ctx):
    """最后一天深夜的会话里，操作可能顺延过午夜；模拟期之外没有数据，所以截在 06-30 23:59:59。"""
    return np.minimum(t, ctx.n_days - SEC)


def _add_shock(st, ids, hit, counter, size, cap=2):
    """体验冲击：每类体验最多计 cap 次（第 3 次失败的边际伤害不再增加）。"""
    sel = ids[hit]
    st.shock[sel[counter[sel] < cap]] += size
    counter[sel] += 1


def onboarding(ids, new, dr, S, n_tot, st, ctx, rec):
    rows = np.arange(len(ids))
    adj = ctx.rate["onboard_adj"][ids] + P.ONBOARD_Z * ctx.z[ids]    # z 高 → 更可能完成（选择偏差）
    for name, flag, t_arr, day0, later, key in [
        ("biometric_enabled", st.bio_on, st.bio_t, P.BIO_DAY0_LOGIT, P.BIO_LATER_LOGIT, "bio"),
        ("backup_completed", st.backup_on, st.backup_t, P.BACKUP_DAY0_LOGIT, P.BACKUP_LATER_LOGIT, "bk"),
    ]:
        # 生物识别、恢复备份都是"给钱包"做的设置：必须先有钱包
        do = st.wallet_on[ids] & ~flag[ids] & (dr[key] < _sigmoid(np.where(new, day0, later) + adj))
        # 注册当天：在注册完成后的引导页里完成；以后：在当天某个会话里完成
        anchor = np.where(new, S[:, 0], S[rows, _pick(dr["pick_" + key], n_tot)])
        t = _clip(anchor + _offset(dr["off_" + key]), ctx)
        flag[ids[do]] = True
        t_arr[ids[do]] = t[do]
        rec.event(ids[do], t[do], name)
    do = st.wallet_on[ids] & (dr["dapp"] < ctx.rate["dapp_p"][ids])
    t = _clip(S[rows, _pick(dr["pick_dapp"], n_tot)] + _offset(dr["off_dapp"]), ctx)
    rec.event(ids[do], t[do], "connect_dapp")


def _tx(kind, d, do, ids, t, amount, dr, ctx, rec, has_coupon=None):
    txd = draw_tx(kind, d, amount, dr["chain_" + kind], dr["token_" + kind], dr["gas_" + kind],
                  dr["fail_" + kind], ctx.gas_mult)
    # 召回券 = 跨链服务费减免：持券用户的这笔成功跨链，服务费最多减 $5。
    # fee_usd 仍记原价（毛收入），抵扣额单独记在 coupon_discount_usd（= 活动真实成本）
    used = do & ~txd["failed"] & (has_coupon if has_coupon is not None else False)
    txd["discount"] = np.where(used, np.minimum(txd["fee"], P.COUPON_VALUE_USD), 0.0)
    rec.tx(ids[do], t[do], kind, {k: v[do] for k, v in txd.items()}, amount[do])
    if kind in TX_WITH_EVENT:
        rec.event(ids[do], t[do], kind, txd["reason"][do])
    return txd


def money(d, ids, new, dr, S, n_tot, st, ctx, rec, treated):
    """资金行为发生在当天同一个"交易会话"里，按固定顺序（先充值，后花钱），时间依次递增。"""
    k = len(ids)
    r = {name: arr[ids] for name, arr in ctx.rate.items()}
    bal = st.balance
    clock = S[np.arange(k), _pick(dr["pick_tx"], n_tot)] + 20 * SEC

    def step(do, off_u):
        nonlocal clock
        t = _clip(clock + _offset(off_u), ctx)
        clock = np.where(do, t, clock)
        return t

    # 0. 注册时没建成钱包的人补建钱包
    do = ~st.wallet_on[ids] & ~new & (dr["wallet"] < P.WALLET_LATER_P)
    t = step(do, dr["off_wallet"])
    st.wallet_on[ids[do]] = True
    rec.event(ids[do], t[do], "wallet_created")

    # 1. 充值：首充概率随 z 上升；大跌周减半；召回券用户余额不足时先充值再跨链
    first = st.lifetime_dep[ids] == 0
    first_logit = r["first_dep_logit"] + P.FIRST_DEP_Z * ctx.z[ids] + P.FIRST_DEP_DAY0_ADJ * new
    p_dep = np.where(first, _sigmoid(first_logit), r["repeat_dep_p"])
    p_dep = p_dep * (P.CRASH_DEPOSIT_MULT if ctx.crash[d] else 1.0)
    has_coupon = treated & np.isnan(st.redeemed_t[ids])              # 持有未用的券
    coupon = has_coupon & (dr["coupon"] < REDEEM_P_ARR[st.value_tier[ids]])  # 今天专门去用券
    need_cash = coupon & (bal[ids] < 10)
    do = st.wallet_on[ids] & ((dr["do_deposit"] < p_dep) | need_cash)
    amount = r["dep_scale"] * np.exp(P.DEP_SIGMA * dr["z_dep"])
    amount = np.round(np.where(need_cash, np.maximum(amount, 20.0), amount), 2)
    t = step(do, dr["off_deposit"])
    ok = do & ~_tx("deposit", d, do, ids, t, amount, dr, ctx, rec)["failed"]
    newly = ok & first
    st.first_dep_t[ids[newly]] = t[newly]
    bal[ids[ok]] += amount[ok]
    st.lifetime_dep[ids[ok]] += amount[ok]

    # 2. 理财赎回（后台交易，没有前端事件）；大跌周赎回更多
    p_red = P.EARN_REDEEM_P * (P.CRASH_REDEEM_MULT if ctx.crash[d] else 1.0)
    do = (st.earn_bal[ids] > 0) & (dr["do_earn_redeem"] < p_red)
    amount = st.earn_bal[ids].copy()
    t = step(do, dr["off_earn_redeem"])
    _tx("earn_redeem", d, do, ids, t, amount, dr, ctx, rec)
    bal[ids[do]] += amount[do]
    st.earn_bal[ids[do]] = 0.0

    # 3. 兑换 & 4. 跨链：只扣费用；记录手续费冲击、跨链失败
    for kind, min_bal, lo, hi in [("swap", 5.0, 0.1, 0.6), ("bridge", 10.0, 0.2, 0.9)]:
        want = dr["do_" + kind] < r[kind + "_p"]
        if kind == "bridge":
            want = want | coupon                          # 召回券：回流后用券跨链
        do = (bal[ids] >= min_bal) & want
        amount = np.round(bal[ids] * (lo + (hi - lo) * dr["amt_" + kind]), 2)
        t = step(do, dr["off_" + kind])
        txd = _tx(kind, d, do, ids, t, amount, dr, ctx, rec,
                  has_coupon=has_coupon if kind == "bridge" else None)
        paid = txd["fee"] - txd["discount"] + txd["gas"]               # 用户实际付出的费用
        bal[ids[do]] = np.maximum(bal[ids[do]] - paid[do], 0.0)
        _add_shock(st, ids, do & is_fee_shock(amount, txd), st.n_fee_shock, P.SHOCK_FEE)
        if kind == "bridge":
            _add_shock(st, ids, do & txd["failed"], st.n_bridge_fail, P.SHOCK_BRIDGE_FAIL)
            used = txd["discount"] > 0
            st.redeemed_t[ids[used]] = t[used]
            st.coupon_cost[ids[used]] = txd["discount"][used]

    # 5. 理财申购：余额的一部分转入 Earn
    do = (bal[ids] >= 50) & (dr["do_earn_subscribe"] < r["earn_p"])
    amount = np.round(bal[ids] * (0.2 + 0.4 * dr["amt_earn_subscribe"]), 2)
    t = step(do, dr["off_earn_subscribe"])
    _tx("earn_subscribe", d, do, ids, t, amount, dr, ctx, rec)
    bal[ids[do]] -= amount[do]
    st.earn_bal[ids[do]] += amount[do]

    # 6. 转出 & 7. 提现（大跌周提现 ×3；羊毛用户几乎全部提走）
    w_mult = P.CRASH_WITHDRAW_MULT if ctx.crash[d] else 1.0
    for kind, p, lo in [("transfer_out", r["transfer_p"], np.full(k, 0.1)),
                        ("withdraw", r["withdraw_p"] * w_mult, np.where(r["is_hunter"], 0.8, 0.3))]:
        do = (bal[ids] >= 5.0) & (dr["do_" + kind] < p)
        hi = 0.5 if kind == "transfer_out" else 1.0
        amount = np.round(bal[ids] * (lo + (hi - lo) * dr["amt_" + kind]), 2)
        t = step(do, dr["off_" + kind])
        txd = _tx(kind, d, do, ids, t, amount, dr, ctx, rec)
        spent = np.where(txd["failed"], 0.0, amount) + txd["gas"]
        bal[ids[do]] = np.maximum(bal[ids[do]] - spent[do], 0.0)
        _add_shock(st, ids, do & is_fee_shock(amount, txd), st.n_fee_shock, P.SHOCK_FEE)


def check_aha(ids, st, ctx):
    """GT1：首充 + 生物识别 + 恢复备份 三件事都在注册后 72 小时内完成 → 从第二天起获得 aha 加成。"""
    cand = ids[~st.aha_on[ids]]
    done_t = np.maximum(np.maximum(st.bio_t[cand], st.backup_t[cand]), st.first_dep_t[cand])
    hit = np.isfinite(done_t) & (done_t - ctx.reg_t[cand] <= P.AHA_WINDOW_DAYS)
    st.aha_on[cand[hit]] = True
    st.aha_t[cand[hit]] = done_t[hit]
