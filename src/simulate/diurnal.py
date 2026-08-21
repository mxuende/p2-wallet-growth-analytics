"""一天之内的时刻分布（日内节律）：把 [0,1) 的均匀随机数变成"有晚高峰"的时刻。

背景：真实 App 的打开时间有明显的晚高峰、凌晨低谷，而且用户分布在不同时区 ——
在 UTC 下看到的曲线是几个地区各自高峰的叠加。如果会话在一天内均匀分布，
"推送几点发最好""事故在几点影响最大"这类按小时的分析就没有信号可找。
做法：当地时间的 24 小时权重按地区层级平移成 UTC 权重，再用分段线性 CDF 的反函数抽样（小时内均匀）。
"""
import numpy as np

from src.simulate import params as P


def _tables():
    w_local = np.asarray(P.HOURLY_LOCAL_WEIGHT, dtype=float)
    # UTC 第 h 小时 = 当地第 (h + offset) 小时；np.roll(a, -k)[h] == a[(h + k) % 24]
    w = np.stack([np.roll(w_local, -off) for off in P.TIER_UTC_OFFSET_H])
    w = w / w.sum(axis=1, keepdims=True)
    cdf = np.concatenate([np.zeros((len(w), 1)), np.cumsum(w, axis=1)], axis=1)
    cdf[:, -1] = 1.0                       # 消掉浮点累加误差，保证反函数的值域正好是 [0, 1]
    return w, cdf


W, CDF = _tables()                         # (地区层级, 24) 每小时概率；(地区层级, 25) 累计概率


def cdf(x, tier):
    """一天中时刻比例 x ∈ [0, 1] 之前的概率质量。x 与 tier 可以广播。"""
    hx = np.clip(x, 0.0, 1.0) * 24
    h = np.minimum(hx.astype(int), 23)
    return CDF[tier, h] + (hx - h) * W[tier, h]


def inverse(p, tier):
    """cdf 的反函数：p ∈ [0, 1] → 时刻比例。地区层级只有 3 个，按层级循环（不是逐条事件循环）。"""
    p, tier = np.broadcast_arrays(np.asarray(p, dtype=float), tier)
    out = np.empty(p.shape)
    for t in range(len(W)):
        m = tier == t
        h = np.clip(np.searchsorted(CDF[t], p[m], side="right") - 1, 0, 23)
        out[m] = (h + (p[m] - CDF[t, h]) / W[t, h]) / 24
    return np.clip(out, 0.0, 1.0)
