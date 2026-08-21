"""获客：每天从哪些渠道来多少人、他们是谁（地区、设备、注册方式、用户画像、获客成本）。

背景：渠道质量分析（GT3）的前提是"渠道 → 用户画像 → 行为"这条因果链。
这里先按渠道生成注册量，再由渠道决定画像比例：空投活动带来大量羊毛用户（便宜但留不住），
KOL 带来的人少但更多是交易型/链上高阶用户。
"""
import numpy as np
import pandas as pd

from config import N_DAYS
from src.simulate import diurnal
from src.simulate import params as P
from src.simulate.incidents import OS_NAMES, version_index

MAX_SIGNUP_TOD = 0.985   # 注册在 23:38 UTC 前开始，保证整个注册流程（≤15 分钟）落在同一个自然日


def categorical(u, probs):
    """向量化的"按行概率抽类别"：u 是 [0,1) 均匀数，probs 是 (n, k) 每行概率。"""
    cum = np.cumsum(probs, axis=1)
    return np.minimum((u[:, None] > cum).sum(axis=1), probs.shape[1] - 1)


def daily_signup_weights(n_days, flags):
    """(天, 渠道) 的相对权重：自然增长 × 周末 × 大跌周 × 空投活动。"""
    d = np.arange(n_days)
    growth = 1 + (P.SIGNUP_GROWTH_END - 1) * d / (N_DAYS - 1)
    day_w = growth * np.where(flags["weekend"], P.SIGNUP_WEEKEND_MULT, 1.0)
    day_w *= np.where(flags["crash"], P.SIGNUP_CRASH_MULT, 1.0)
    w = day_w[:, None] * P.CHANNEL_BASE_SHARE[None, :]
    airdrop = P.CHANNELS.index("airdrop_campaign")
    w[:, airdrop] *= np.where(flags["airdrop"], P.AIRDROP_CAMPAIGN_MULT, 1.0)
    return w


def sample_users(seed, n_signups, n_days, flags, lookup):
    """生成所有"开始注册"的人（含后来放弃的）。返回内部用的 DataFrame（数值编码）。"""
    rng = np.random.default_rng([seed, 1])
    w = daily_signup_weights(n_days, flags)
    counts = rng.poisson(n_signups * w / w.sum())                  # 每天每渠道的人数
    n_ch = len(P.CHANNELS)
    day = np.repeat(np.repeat(np.arange(n_days), n_ch), counts.ravel())
    channel = np.repeat(np.tile(np.arange(n_ch), n_days), counts.ravel())
    u_tod = rng.random(len(day))
    # 地区层级：空投更多来自新兴市场（T3），KOL 更偏 T1。要先于注册时刻抽出，因为时区决定一天里几点注册
    tier_p = np.array([P.TIER_P_BY_CHANNEL.get(c, P.TIER_P_DEFAULT) for c in P.CHANNELS])
    tier = categorical(rng.random(len(day)), tier_p[channel])
    reg_t = day + diurnal.inverse(u_tod * diurnal.cdf(MAX_SIGNUP_TOD, tier), tier)
    order = np.argsort(reg_t, kind="stable")                        # user_id 按注册先后编号
    day, channel, reg_t, tier = day[order], channel[order], reg_t[order], tier[order]
    n = len(reg_t)

    os_code = (rng.random(n) < P.ANDROID_SHARE_BY_TIER[tier]).astype(int)   # 1 = Android
    phone = rng.random(n) < P.PHONE_SHARE_BY_TIER[tier]
    mix = np.array([P.ARCHETYPE_MIX[c] for c in P.CHANNELS])
    arch = categorical(rng.random(n), mix[channel])
    z = rng.standard_normal(n)   # 潜在投入度：既影响留存，也影响是否完成激活行为（选择偏差来源）
    noise = np.exp(rng.normal(-P.CAC_SIGMA**2 / 2, P.CAC_SIGMA, n))
    cac = np.round(P.CAC_MEAN[channel] * noise, 2)
    upgrade_lag = rng.exponential(P.UPGRADE_LAG_MEAN_DAYS, n)
    # 新装 App 的人拿到的是注册时刻的最新版本
    ver_idx = version_index(lookup, os_code, reg_t)
    version = np.empty(n, dtype=object)
    for code, (_, versions) in lookup.items():
        m = os_code == code
        version[m] = versions[ver_idx[m]]
    # 基础活跃倾向（logit）：画像 + 个人 z + 地区 + iOS
    base = (P.ARCH["base_logit"][arch] + P.SIGMA_Z * z + P.TIER_LOGIT[tier]
            + P.IOS_LOGIT * (os_code == 0))
    return pd.DataFrame({
        "user_id": np.arange(100_001, 100_001 + n, dtype="int64"), "reg_t": reg_t,
        "reg_day": day.astype(int), "channel": channel, "tier": tier, "os": os_code,
        "phone": phone, "arch": arch, "z": z, "base": base, "cac": cac,
        "upgrade_lag": upgrade_lag, "ver_idx": ver_idx, "version": version,
    })


def users_table(u, signup, to_timestamp):
    """对外发布的 users 表（字符串取值、时间戳）。"""
    complete_ts = to_timestamp(np.nan_to_num(signup["complete_t"]))
    complete_ts = np.where(signup["registered"], complete_ts, np.datetime64("NaT", "us"))
    return pd.DataFrame({
        "user_id": u["user_id"].to_numpy(),
        "register_ts": to_timestamp(u["reg_t"].to_numpy()),
        "signup_method": np.where(u["phone"], "phone", "email"),
        "channel": np.array(P.CHANNELS)[u["channel"]],
        "country_tier": np.array(P.TIERS)[u["tier"]],
        "device_os": np.array(OS_NAMES)[u["os"]],
        "app_version_at_signup": u["version"].astype(str).to_numpy(),
        "acquisition_cost_usd": u["cac"].to_numpy(dtype=float),
        "register_complete_ts": complete_ts.astype("datetime64[us]"),
        "is_registered": signup["registered"],
    }).astype({"signup_method": "str", "channel": "str", "country_tier": "str",
               "device_os": "str", "app_version_at_signup": "str"})
