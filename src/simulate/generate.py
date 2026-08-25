"""模拟器总入口：python -m src.simulate.generate

背景：一条命令从零生成 Aurora Wallet（虚构产品）半年的全部业务数据和标准答案，
同一个种子永远得到同样的数据（可复现）。流程：
  日历/版本/市场 → 获客(users) → 注册漏斗(signup) → 按天模拟行为(behavior + actions)
  → 反事实模拟（算 GT1、GT5 的真实因果效应）→ 拼表(events/transactions/…) → 标准答案(gt) → parquet
"""
import argparse
import dataclasses
import shutil
import time

import numpy as np
import pandas as pd

from config import EXP_ASSIGN_DATE, EXP_WINDOW_DAYS, GT_DIR, N_DAYS, N_SIGNUPS, RAW_DIR, SEED
from src.simulate import ground_truth as G
from src.simulate import params as P
from src.simulate.behavior import Recorder, SimContext, UserState, run_days
from src.simulate.events import build_events, build_sessions, push_events
from src.simulate.experiment import build_exp_assignment, experiment_push, experiment_truth
from src.simulate.incidents import (build_app_releases, build_gas, build_market, calendar_flags,
                                    day_of, incident_catalog, release_lookup, to_timestamp)
from src.simulate.signup import simulate_signup
from src.simulate.transactions import build_transactions
from src.simulate.users import sample_users, users_table


def make_context(seed, n_days, u, signup, mkt_r, flags, gas_mult):
    """把用户属性按画像展开成每个用户自己的行为参数。"""
    a, tier = u["arch"].to_numpy(), u["tier"].to_numpy()
    A = P.ARCH
    rate = {name: A[name][a] for name in ("extra_sess", "repeat_dep_p", "swap_p", "bridge_p", "dapp_p",
                                           "earn_p", "transfer_p", "withdraw_p", "crypto_share",
                                           "onboard_adj")}
    rate["first_dep_logit"] = np.log(A["first_dep_p"][a] / (1 - A["first_dep_p"][a]))
    rate["dep_scale"] = A["dep_median"][a] * P.TIER_DEP_MULT[tier]
    rate["is_hunter"] = a == P.ARCHETYPES.index("airdrop_hunter")
    d_assign = day_of(EXP_ASSIGN_DATE.isoformat())
    if d_assign + EXP_WINDOW_DAYS > n_days:      # 小规模测试数据覆盖不到实验期 → 不做实验
        d_assign = -1
    return SimContext(
        seed=seed, n_days=n_days, registered=signup["registered"], reg_day=u["reg_day"].to_numpy(),
        reg_t=u["reg_t"].to_numpy(), tier=u["tier"].to_numpy(), complete_t=signup["complete_t"], arch=a,
        z=u["z"].to_numpy(), base=u["base"].to_numpy(), rate=rate, mkt_r=mkt_r,
        weekend=flags["weekend"], crash=flags["crash"], gas_mult=gas_mult, d_assign=d_assign)


def run_counterfactuals(ctx, signup, snapshot, log):
    """同一批随机数、只改一个开关再跑一遍 → 逐人对比得到真实因果效应。"""
    cf = {"exp_none": None, "exp_all": None}
    if snapshot is not None:
        window = range(ctx.d_assign, ctx.d_assign + EXP_WINDOW_DAYS)
        for mode in ("none", "all"):
            st = snapshot.copy()
            run_days(st, ctx, window, exp_mode=mode, assign=False)
            cf["exp_" + mode] = st
        log("  反事实：召回实验（全不发券 / 全发券）完成")
    for name, overrides in [("no_aha", {"beta_aha": 0.0}),
                            ("no_effects", {"beta_aha": 0.0, "beta_bio": 0.0, "beta_hold": 0.0})]:
        st = UserState.initial(len(ctx.reg_t), signup, ctx.reg_day)
        # dataclasses.replace 生成"只有效应开关不同"的新 ctx（原 ctx 不被改动）：其余输入和随机数流完全一样，
        # 两次运行逐人相减才是纯粹的因果效应，不会混进"换了一批随机数"的噪声
        run_days(st, dataclasses.replace(ctx, **overrides), range(ctx.n_days))
        cf[name] = st
        log(f"  反事实：{name} 完成")
    return cf


def _empty_exp_assignment():
    return pd.DataFrame({
        "user_id": pd.Series(dtype="int64"), "experiment_id": pd.Series(dtype="str"),
        "exp_group": pd.Series(dtype="str"), "assigned_ts": pd.Series(dtype="datetime64[us]"),
        "value_tier": pd.Series(dtype="str"), "coupon_value_usd": pd.Series(dtype="float64"),
        "coupon_redeemed_ts": pd.Series(dtype="datetime64[us]")})


def generate(n_signups=N_SIGNUPS, n_days=N_DAYS, seed=SEED, verbose=False):
    """生成全部表。返回 {"main": {表名: DataFrame}, "gt": {表名: DataFrame}}。"""
    log = print if verbose else (lambda *a: None)
    t0 = time.perf_counter()
    flags = calendar_flags(n_days)
    releases = build_app_releases()
    lookup = release_lookup(releases)
    mkt_r, market = build_market(seed, n_days)
    u = sample_users(seed, n_signups, n_days, flags, lookup)
    signup = simulate_signup(seed, u)
    ctx = make_context(seed, n_days, u, signup, mkt_r, flags, build_gas(seed, n_days))
    log(f"[{time.perf_counter() - t0:5.1f}s] 用户 {len(u):,}（完成注册 {signup['registered'].sum():,}）")

    st = UserState.initial(len(u), signup, ctx.reg_day)
    rec = Recorder()
    snapshot = run_days(st, ctx, range(n_days), rec)
    log(f"[{time.perf_counter() - t0:5.1f}s] 真实世界逐日模拟完成")
    cf = run_counterfactuals(ctx, signup, snapshot, log)
    log(f"[{time.perf_counter() - t0:5.1f}s] 反事实模拟完成")

    users = users_table(u, signup, to_timestamp)
    sessions = build_sessions(u, rec.table("sessions"))
    pushes = push_events(seed, u, signup["registered"], n_days, sessions)
    exp_push = experiment_push(st, ctx) if ctx.d_assign >= 0 else {"user": np.array([], int),
                                                                   "sec": np.array([], np.int64)}
    events = build_events(u, signup["events"], rec.table("events"), sessions, pushes, exp_push, lookup)
    tx = build_transactions(rec.table("tx"), u["user_id"].to_numpy())
    bal = rec.table("balance")
    balance_daily = pd.DataFrame({
        "user_id": u["user_id"].to_numpy()[bal["user_idx"]],
        "date": market["date"].to_numpy()[bal["day"]], "net_worth_usd": bal["nw"]})
    exp_assignment = (build_exp_assignment(u, st, ctx, to_timestamp) if ctx.d_assign >= 0
                      else _empty_exp_assignment())
    main = {"users": users, "events": events, "transactions": tx, "app_releases": releases,
            "market_index_daily": market, "exp_assignment": exp_assignment,
            "balance_daily": balance_daily}
    log(f"[{time.perf_counter() - t0:5.1f}s] 业务表完成：events {len(events):,} 行，"
        f"transactions {len(tx):,} 行")

    incidents = incident_catalog(releases)
    gt = {
        "user_labels": G.user_labels(u, signup, st, cf, ctx, to_timestamp),
        "incidents": incidents,
        "incident_impact": G.incident_impact(incidents, users, signup, st, events, tx, ctx),
        "churn_drivers": G.churn_drivers(),
        "aha_effect": G.aha_effect(st, cf, ctx),
        "channel_truth": G.channel_truth(users, st, tx, ctx),
        "experiment_truth": (experiment_truth(st, cf["exp_none"].exp_ret, cf["exp_all"].exp_ret)
                             if ctx.d_assign >= 0 else experiment_truth(st, st.exp_ret, st.exp_ret)),
    }
    log(f"[{time.perf_counter() - t0:5.1f}s] 标准答案（gt）完成")
    return {"main": main, "gt": gt}


def write_outputs(data, raw_dir=RAW_DIR, gt_dir=GT_DIR):
    """写 parquet。先清空旧目录，保证重复运行结果完全一致（安全覆盖）。"""
    for part, folder in (("main", raw_dir), ("gt", gt_dir)):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
        for name, df in data[part].items():
            df.to_parquet(folder / f"{name}.parquet", index=False)


def main():
    parser = argparse.ArgumentParser(description="生成 Aurora Wallet 模拟数据（虚构产品）")
    parser.add_argument("--n-signups", type=int, default=N_SIGNUPS)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    t0 = time.perf_counter()
    data = generate(n_signups=args.n_signups, seed=args.seed, verbose=True)
    write_outputs(data)
    print(f"完成，用时 {time.perf_counter() - t0:.1f} 秒；输出：{RAW_DIR} 与 {GT_DIR}")


if __name__ == "__main__":
    main()
