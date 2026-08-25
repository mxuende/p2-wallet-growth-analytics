"""日历与外部事件：版本发布、币价指数、gas 价格、事故清单（GT2 版本事故、GT6 币价大跌周）。

背景：留存/活跃的变化可能来自产品（发版出 bug）也可能来自市场（币价大跌）。
模拟器把这两类"外部冲击"放在同一个文件里，分析时就要学会把它们区分开。
时间约定：模拟器内部用"距 2026-01-01 00:00 UTC 的天数（小数）"表示时刻，最后统一转成时间戳。
"""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from config import N_DAYS, SIM_START
from src.simulate import params as P

EPOCH = np.datetime64(SIM_START.isoformat() + "T00:00:00", "s")

RELEASES = [  # (版本, 系统, 发布日期, 发布说明)；发布时间统一为 10:00 UTC
    ("3.0.0", "both", "2025-12-10", "基线版本"),
    ("3.0.1", "both", "2026-01-20", "稳定性修复"),
    ("3.1.0", "both", "2026-02-17", "新增 Earn 理财入口"),
    ("3.1.1", "both", "2026-03-24", "跨链路由优化"),
    ("3.2.0", "both", "2026-04-08", "注册流程改版（验证码模块升级）"),
    ("3.2.1", "Android", "2026-04-18", "修复若干登录注册相关问题"),
    ("3.2.1", "iOS", "2026-04-21", "界面细节优化"),
    ("3.3.0", "both", "2026-05-20", "dApp 浏览器改版"),
    ("3.3.1", "both", "2026-06-16", "性能优化"),
]
RELEASE_HOUR = 10
OS_NAMES = ["iOS", "Android"]          # 内部编码：0 = iOS，1 = Android


def day_of(iso_date):
    """日期字符串 → 第几天（0 = 2026-01-01）。"""
    return (date.fromisoformat(iso_date) - SIM_START).days


def to_timestamp(t_days):
    """小数天数 → datetime64[us]（先四舍五入到秒，方便阅读）。"""
    secs = np.round(np.asarray(t_days, dtype=float) * 86400).astype("int64")
    return (EPOCH + secs.astype("timedelta64[s]")).astype("datetime64[us]")


def calendar_flags(n_days):
    """每天的日历标记：是否周末、是否币价大跌周、是否空投活动期。"""
    days = [SIM_START + timedelta(days=i) for i in range(n_days)]
    weekend = np.array([d.weekday() >= 5 for d in days])
    crash = np.zeros(n_days, bool)
    c0 = day_of(P.CRASH_START)
    crash[c0:c0 + P.CRASH_DAYS] = True
    airdrop = np.zeros(n_days, bool)
    for start, end in P.AIRDROP_CAMPAIGNS:
        airdrop[max(day_of(start), 0):day_of(end) + 1] = True
    return {"weekend": weekend, "crash": crash[:n_days], "airdrop": airdrop[:n_days]}


def build_app_releases():
    rows = []
    for version, os_name, d, notes in RELEASES:
        for os_ in (OS_NAMES if os_name == "both" else [os_name]):
            rows.append((version, os_, pd.Timestamp(d) + pd.Timedelta(hours=RELEASE_HOUR), notes))
    df = pd.DataFrame(rows, columns=["version", "device_os", "release_ts", "notes"])
    df["release_ts"] = df["release_ts"].astype("datetime64[us]")
    return df.sort_values(["release_ts", "device_os"], kind="stable").reset_index(drop=True)


def release_lookup(releases):
    """每个系统的 (发布时刻[天], 版本号) 数组，供向量化查找"某时刻装的是哪个版本"。"""
    out = {}
    for code, os_ in enumerate(OS_NAMES):
        r = releases[releases["device_os"] == os_]
        t = (r["release_ts"].values - EPOCH.astype("datetime64[us]")) / np.timedelta64(1, "D")
        out[code] = (t.astype(float), r["version"].to_numpy(dtype=object))
    return out


def version_index(lookup, os_code, t_days):
    """向量化：给定系统和时刻，返回当时最新版本在该系统版本列表里的下标。"""
    idx = np.zeros(len(t_days), dtype=int)
    for code, (rel_t, _) in lookup.items():
        m = os_code == code
        idx[m] = np.searchsorted(rel_t, t_days[m], side="right") - 1
    return idx


def build_market(seed, n_days):
    """虚构的加密市场指数（起点 1000）。总是先生成完整 181 天，再截取，保证小规模运行是全量的前缀。"""
    rng = np.random.default_rng([seed, 11])
    r = rng.normal(P.MKT_DRIFT, P.MKT_VOL, size=N_DAYS)
    c0 = day_of(P.CRASH_START)
    r[c0:c0 + P.CRASH_DAYS] = P.CRASH_RETURNS                      # GT6：大跌周
    r[c0 + P.CRASH_DAYS:c0 + P.CRASH_DAYS + P.REBOUND_DAYS] += P.REBOUND_DRIFT   # 之后部分反弹
    index = 1000 * np.cumprod(1 + r)
    dates = pd.date_range(SIM_START, periods=N_DAYS, freq="D").astype("datetime64[us]")
    df = pd.DataFrame({"date": dates, "crypto_index": np.round(index, 2)})
    return r[:n_days], df.iloc[:n_days].reset_index(drop=True)


def build_gas(seed, n_days):
    """每天每条链的 gas 价格倍数：日常波动 + 以太坊拥堵日 + 大跌周链上拥堵。"""
    rng = np.random.default_rng([seed, 12])
    mult = np.exp(rng.normal(0, P.GAS_DAY_SIGMA, size=(N_DAYS, len(P.CHAINS))))
    spike_days = rng.choice(N_DAYS, size=P.ETH_GAS_SPIKE_DAYS, replace=False)
    mult[spike_days, 0] *= P.ETH_GAS_SPIKE_MULT
    mult[calendar_flags(N_DAYS)["crash"]] *= P.CRASH_GAS_MULT
    return mult[:n_days]


def incident_catalog(releases):
    """gt.incidents：两起"外部冲击"的标准答案（时间、范围、机制）。"""
    rel = releases.set_index(["version", "device_os"])["release_ts"]
    gt2_start, gt2_end = rel[(P.GT2_VERSION, P.GT2_OS)], rel[("3.2.1", P.GT2_OS)]
    c0 = pd.Timestamp(P.CRASH_START)
    rows = [
        {"incident_id": 1, "gt_id": "GT2", "name": "Android v3.2.0 手机号注册短信验证码失败",
         "start_ts": gt2_start, "end_ts": gt2_end, "device_os": P.GT2_OS,
         "signup_method": P.GT2_METHOD, "app_version": P.GT2_VERSION,
         "funnel_step": "otp_sent → otp_verified", "error_code": "SMS_OTP_TIMEOUT",
         "mechanism": (f"单次验证码成功率从约 0.83–0.90 降到 {P.OTP_SUCCESS_BUG}；受影响注册用户投入度 "
                       f"logit {P.GT2_SHOCK}，经历过失败的再 {P.GT2_FAIL_EXTRA}；v3.2.1 修复")},
        {"incident_id": 2, "gt_id": "GT6", "name": "币价大跌周（市场事件，非产品问题）",
         "start_ts": c0, "end_ts": c0 + pd.Timedelta(days=P.CRASH_DAYS),
         "device_os": "all", "signup_method": "all", "app_version": "all",
         "funnel_step": "全链路", "error_code": None,
         "mechanism": (f"指数一周约 -28%；活跃 logit {P.CRASH_LOGIT}，充值概率 ×{P.CRASH_DEPOSIT_MULT}，"
                       f"提现 ×{P.CRASH_WITHDRAW_MULT}，新增 ×{P.SIGNUP_CRASH_MULT}，gas ×{P.CRASH_GAS_MULT}")},
    ]
    df = pd.DataFrame(rows)
    for c in ("start_ts", "end_ts"):
        df[c] = df[c].astype("datetime64[us]")
    return df
