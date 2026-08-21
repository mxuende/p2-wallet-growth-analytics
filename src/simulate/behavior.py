"""用户行为的核心：按天推进的"投入度"模型（engagement model）。

背景：留存/流失不是随手设一个比例，而是每个用户每天"要不要打开 App"的结果。
每天对每个已注册用户算一次活跃概率：
    logit(p) = 基础倾向(画像+个人z+地区+系统) + 累计体验冲击(GT2/GT4) + 生物识别 + aha(GT1) + 持仓
               - γ·ln(1+注册天数)   ← 生命周期衰减，留存曲线呈幂律下降
               - κ·ln(距上次活跃天数) ← 习惯流失：越久不来越不会来（GT4"长期不打开"）
               + 周末 + 大跌周(GT6) + 召回券(GT5)
活跃的人再去做充值/兑换/跨链等行为（actions.py），行为带来的体验（跨链失败、手续费冲击、净值下跌）
会反过来改变之后的投入度 —— 所以 GT4 的流失驱动在生成器里是真正的"因果"。
循环只按"天"走（181 次），每天对所有用户做向量化计算，没有逐事件的 Python 循环。
"""
from dataclasses import dataclass, fields

import numpy as np

from config import EXP_WINDOW_DAYS
from src.simulate import actions, diurnal, experiment
from src.simulate import params as P
from src.simulate.events import EV
from src.simulate.transactions import TX

TX_LOOP_KINDS = ["deposit", "earn_redeem", "swap", "bridge", "earn_subscribe", "transfer_out",
                 "withdraw"]
# 每天每个已注册用户都抽同样一组随机数（不管活不活跃）→ 反事实模拟时"同一个人同一天抽到同样的骰子"
UNIFORM_STREAMS = (["act", "pick_tx", "pick_bio", "pick_bk", "pick_dapp", "bio", "bk", "dapp",
                    "wallet", "coupon", "off_bio", "off_bk", "off_dapp", "off_wallet"]
                   + [f"{s}_{k}" for k in TX_LOOP_KINDS
                      for s in ("do", "amt", "chain", "token", "fail", "off")])
NORMAL_STREAMS = ["z_dep"] + [f"gas_{k}" for k in TX_LOOP_KINDS]
TRACK_AGES = [1, 7, 14, 30]      # 记录"注册后第 n 天是否活跃"；另加第 5 列 = 第 28–34 天任意活跃


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


@dataclass
class SimContext:
    """不随时间变化的输入：用户属性、每日日历，以及可以关掉做反事实的效应开关。"""
    seed: int
    n_days: int
    registered: np.ndarray
    reg_day: np.ndarray
    reg_t: np.ndarray
    tier: np.ndarray              # 地区层级 0/1/2：决定时区（日内节律）
    complete_t: np.ndarray
    arch: np.ndarray
    z: np.ndarray
    base: np.ndarray
    rate: dict                    # 每个用户的行为参数（由画像、地区展开）
    mkt_r: np.ndarray             # 每日市场收益率
    weekend: np.ndarray
    crash: np.ndarray
    gas_mult: np.ndarray          # (天, 链)
    d_assign: int                 # 召回实验分组日；不在模拟范围内时为 -1
    beta_aha: float = P.BETA_AHA
    beta_bio: float = P.BETA_BIO
    beta_hold: float = P.BETA_HOLD


@dataclass
class UserState:
    """随时间变化的用户状态（每个字段都是长度 = 用户数的数组）。"""
    shock: np.ndarray             # 累计的永久体验冲击（logit）
    last_active: np.ndarray       # 最近一次活跃是第几天
    wallet_on: np.ndarray
    bio_on: np.ndarray
    backup_on: np.ndarray
    aha_on: np.ndarray
    bio_t: np.ndarray
    backup_t: np.ndarray
    first_dep_t: np.ndarray
    aha_t: np.ndarray
    balance: np.ndarray           # 钱包余额（美元，按市场涨跌重估）
    earn_bal: np.ndarray          # 理财里的钱
    lifetime_dep: np.ndarray      # 累计成功充值
    nw_hist: np.ndarray           # 最近 15 天净值（环形缓冲区），用来判断"14 天内净值下跌"
    nw_cool: np.ndarray
    n_bridge_fail: np.ndarray
    n_fee_shock: np.ndarray
    n_nw_shock: np.ndarray
    exp_group: np.ndarray         # -1 未入组，0 对照，1 实验
    value_tier: np.ndarray        # -1 / 0 high / 1 mid / 2 low
    exp_ret: np.ndarray           # 实验窗口内是否回流
    redeemed_t: np.ndarray
    coupon_cost: np.ndarray       # 核销时抵扣的服务费（= 这张券的真实成本）
    track: np.ndarray             # (用户, 5) 留存追踪

    @classmethod
    def initial(cls, n, signup, reg_day):
        f = lambda v, dt=float: np.full(n, v, dtype=dt)  # noqa: E731
        shock = np.where(signup["affected"], P.GT2_SHOCK, 0.0)
        shock += np.where(signup["affected"] & (signup["otp_fail"] > 0), P.GT2_FAIL_EXTRA, 0.0)
        return cls(shock=shock, last_active=reg_day.copy(), wallet_on=signup["wallet_at_signup"].copy(),
                   bio_on=f(False, bool), backup_on=f(False, bool), aha_on=f(False, bool),
                   bio_t=f(np.inf), backup_t=f(np.inf), first_dep_t=f(np.inf), aha_t=f(np.nan),
                   balance=f(0.0), earn_bal=f(0.0), lifetime_dep=f(0.0),
                   nw_hist=np.zeros((15, n)), nw_cool=f(0, int), n_bridge_fail=f(0, int),
                   n_fee_shock=f(0, int), n_nw_shock=f(0, int), exp_group=f(-1, np.int8),
                   value_tier=f(-1, np.int8), exp_ret=f(False, bool), redeemed_t=f(np.nan),
                   coupon_cost=f(0.0),
                   track=np.zeros((n, len(TRACK_AGES) + 1), bool))

    def copy(self):
        return UserState(**{x.name: getattr(self, x.name).copy() for x in fields(self)})


class Recorder:
    """把每天产生的会话/事件/交易/净值攒起来，循环结束后一次性拼接（比逐行 append 快得多）。

    为什么要单独做一个"记录器"：同一个逐日模拟函数既用于真实世界（要记录明细，写成业务表），
    也用于反事实模拟（只关心用户状态，不需要明细）。把"记录"抽出来，换成 NullRecorder 就能复用同一套代码。"""
    def __init__(self):
        self.parts = {"sessions": [], "events": [], "tx": [], "balance": []}

    def session(self, ids, t):
        self.parts["sessions"].append({"user_idx": ids, "t": t})

    def event(self, ids, t, name, err=None):
        err = np.zeros(len(ids), np.int16) if err is None else err.astype(np.int16)
        self.parts["events"].append({"user_idx": ids, "t": t, "err": err,
                                     "name": np.full(len(ids), EV[name], np.int16)})

    def tx(self, ids, t, kind, txd, amount):
        row = {"user_idx": ids, "t": t, "kind": np.full(len(ids), TX[kind], np.int8), "amount": amount}
        row.update({k: txd[k] for k in ("chain", "token", "fee", "gas", "sponsored", "failed", "reason",
                                        "discount")})
        self.parts["tx"].append(row)

    def balance(self, ids, d, nw):
        self.parts["balance"].append({"user_idx": ids, "day": np.full(len(ids), d), "nw": nw})

    def table(self, name):
        rows = self.parts[name]
        return {k: np.concatenate([r[k] for r in rows]) for k in rows[0]}


class NullRecorder(Recorder):
    """反事实模拟只需要状态，不需要明细：所有记录操作都是空操作。"""
    def session(self, *a): pass
    def event(self, *a, **k): pass
    def tx(self, *a): pass
    def balance(self, *a): pass


def activity_logit(d, idx, st, ctx, exp_mode):
    age = d - ctx.reg_day[idx]
    gap = np.maximum(d - st.last_active[idx], 1)        # 1 = 昨天还活跃
    nw = st.balance[idx] + st.earn_bal[idx]
    logit = (ctx.base[idx] + st.shock[idx]
             + ctx.beta_bio * st.bio_on[idx] + ctx.beta_aha * st.aha_on[idx]
             + ctx.beta_hold * (nw >= P.HOLD_MIN_USD)
             - P.GAMMA_AGE * np.log1p(age) - P.KAPPA_GAP * np.log(gap)
             + P.WEEKEND_LOGIT * ctx.weekend[d] + P.CRASH_LOGIT * ctx.crash[d])
    return logit + experiment.treatment_logit(d, idx, st, ctx, exp_mode)


def session_times(d, new, extra, u, complete_t, tier):
    """每个活跃用户当天的会话开始时刻 (k, MAX_SESSIONS)，未用的位置是 inf。
    新用户第 0 列是注册完成时刻（注册会话），其余会话在注册之后。
    时刻按当地晚高峰的日内节律抽：在"注册完成之后"这段条件分布里取反函数，而不是先抽再截断。"""
    n_tot = 1 + extra
    lower = np.where(new, complete_t - d, 0.0)[:, None]
    tier = tier[:, None]
    lo, hi = diurnal.cdf(lower, tier), diurnal.cdf(0.9999, tier)
    tod = np.maximum(diurnal.inverse(lo + (hi - lo) * u, tier), lower)   # max：防浮点误差排到注册之前
    tod[new, 0] = lower[new, 0]
    tod[np.arange(P.MAX_SESSIONS)[None, :] >= n_tot[:, None]] = np.inf
    return d + np.sort(tod, axis=1), n_tot


def update_networth(d, alive, st, ctx, rec):
    """收盘：按市场涨跌重估资产；14 天内净值跌 ≥30% 的用户受到一次"净值冲击"（GT4）。"""
    st.balance[alive] *= 1 + ctx.rate["crypto_share"][alive] * ctx.mkt_r[d]
    st.earn_bal[alive] *= 1 + P.EARN_APY / 365
    nw = st.balance[alive] + st.earn_bal[alive]
    old = st.nw_hist[(d + 1) % 15, alive]               # 14 天前的净值
    hit = (old >= P.NW_MIN_USD) & (nw < (1 - P.NW_DROP_RATIO) * old) & (d >= st.nw_cool[alive])
    st.shock[alive[hit]] += P.SHOCK_NETWORTH
    st.n_nw_shock[alive[hit]] += 1
    st.nw_cool[alive[hit]] = d + P.NW_COOLDOWN
    st.nw_hist[d % 15, alive] = nw
    keep = nw >= 1.0
    rec.balance(alive[keep], d, np.round(nw[keep], 2))


def simulate_day(d, st, ctx, rec, exp_mode):
    alive = np.flatnonzero(ctx.registered & (ctx.reg_day <= d))
    rng = np.random.default_rng([ctx.seed, 7, d])
    m = len(alive)
    dr = {s: rng.random(m) for s in UNIFORM_STREAMS}
    dr.update({s: rng.standard_normal(m) for s in NORMAL_STREAMS})
    sess_u = rng.random((m, P.MAX_SESSIONS))
    extra = np.minimum(rng.poisson(ctx.rate["extra_sess"][alive]), P.MAX_SESSIONS - 1)

    new = ctx.reg_day[alive] == d                       # 注册当天一定"活跃"
    act = new | (dr["act"] < sigmoid(activity_logit(d, alive, st, ctx, exp_mode)))
    ids, new = alive[act], new[act]
    dr = {k: v[act] for k, v in dr.items()}
    S, n_tot = session_times(d, new, extra[act], sess_u[act], ctx.complete_t[ids], ctx.tier[ids])
    rec_mask = np.isfinite(S)
    rec_mask[new, 0] = False                            # 注册会话已在 signup 里记过
    rec.session(np.broadcast_to(ids[:, None], S.shape)[rec_mask], S[rec_mask])

    treated = experiment.treated_now(d, ids, st, ctx, exp_mode)
    actions.onboarding(ids, new, dr, S, n_tot, st, ctx, rec)
    actions.money(d, ids, new, dr, S, n_tot, st, ctx, rec, treated)
    actions.check_aha(ids, st, ctx)

    st.last_active[ids] = d
    age = d - ctx.reg_day[ids]
    for j, a in enumerate(TRACK_AGES):
        st.track[ids[age == a], j] = True
    st.track[ids[(age >= 28) & (age <= 34)], len(TRACK_AGES)] = True
    if ctx.d_assign >= 0 and ctx.d_assign <= d < ctx.d_assign + EXP_WINDOW_DAYS:
        st.exp_ret[ids] = True
    update_networth(d, alive, st, ctx, rec)


def run_days(st, ctx, days, rec=None, exp_mode="factual", assign=True):
    """按天推进。遇到实验分组日先分组，并返回分组后的状态快照（供实验的反事实模拟使用）。"""
    rec = rec if rec is not None else NullRecorder()
    snapshot = None
    for d in days:
        if assign and d == ctx.d_assign:
            experiment.assign(d, st, ctx)
            snapshot = st.copy()
        simulate_day(d, st, ctx, rec, exp_mode)
    return snapshot
