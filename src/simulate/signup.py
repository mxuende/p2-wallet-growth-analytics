"""注册漏斗：register_start → otp_sent → otp_verified → register_complete → wallet_created。

背景：GT2 版本事故就埋在这里。2026-04-08 Android v3.2.0 的短信验证码模块出 bug，
手机号注册的人单次验证码成功率从 ~85% 掉到 42%（error_code = SMS_OTP_TIMEOUT），直到 v3.2.1 修复。
分析师应该能按"版本 × 系统 × 注册方式 × 漏斗步骤"一路下钻定位到它。
"""
import numpy as np

from src.simulate import params as P
from src.simulate.events import ERR, EV
from src.simulate.users import categorical

SEC = 1 / 86400   # 1 秒 = 多少天


def _error_codes(rng, n, spec):
    names, probs = spec
    idx = categorical(rng.random(n), np.tile(probs, (n, 1)))
    return np.array([ERR[x] for x in names])[idx]


def simulate_signup(seed, u):
    """逐个"验证码尝试"向量化模拟（最多 3 次尝试 = 3 轮循环，不是逐用户循环）。"""
    rng = np.random.default_rng([seed, 2])
    n = len(u)
    reg_t = u["reg_t"].to_numpy()
    phone = u["phone"].to_numpy()
    affected = (phone & (u["os"].to_numpy() == 1)
                & (u["version"].to_numpy() == P.GT2_VERSION))          # GT2 受影响人群
    p_ok = np.where(phone, P.OTP_SUCCESS_PHONE_BY_TIER[u["tier"].to_numpy()], P.OTP_SUCCESS_EMAIL)
    p_ok = np.where(affected, P.OTP_SUCCESS_BUG, p_ok)
    # 事故期间短信送达慢：即使成功，从发送到验证也要等更久
    verify_delay = np.where(affected, rng.uniform(90, 300, n), rng.uniform(15, 60, n)) * SEC

    ev_user, ev_t, ev_name, ev_err = [], [], [], []

    def emit(mask, t, name, err=None):
        ev_user.append(np.flatnonzero(mask))
        ev_t.append(t[mask])
        ev_name.append(np.full(mask.sum(), EV[name], dtype=np.int16))
        ev_err.append(np.zeros(mask.sum(), np.int16) if err is None else err[mask])

    everyone = np.ones(n, bool)
    emit(everyone, reg_t + SEC, "register_start")
    clock = reg_t + rng.uniform(10, 40, n) * SEC
    verified = np.zeros(n, bool)
    verified_t = np.full(n, np.nan)
    n_fail = np.zeros(n, int)
    attempt = rng.random(n) < P.P_OTP_REQUEST
    requested = attempt.copy()
    for k in range(3):
        success = attempt & (rng.random(n) < p_ok)
        fail = attempt & ~success
        err = np.where(phone, _error_codes(rng, n, P.OTP_ERRORS_PHONE),
                       _error_codes(rng, n, P.OTP_ERRORS_EMAIL))
        err = np.where(affected, _error_codes(rng, n, P.OTP_ERRORS_BUG), err)
        # 失败的那次尝试，把失败原因记在 otp_sent 事件的 error_code 上
        emit(attempt, clock, "otp_sent", np.where(fail, err, 0).astype(np.int16))
        verified_t = np.where(success, clock + verify_delay, verified_t)
        emit(success, verified_t, "otp_verified")
        verified |= success
        n_fail += fail
        clock = clock + rng.uniform(60, 150, n) * SEC
        retry_p = P.OTP_RETRY_P[k] if k < 2 else 0.0
        attempt = fail & (rng.random(n) < retry_p)

    registered = verified & (rng.random(n) < P.P_COMPLETE_AFTER_OTP)
    complete_t = np.where(registered, verified_t + rng.uniform(20, 90, n) * SEC, np.nan)
    emit(registered, complete_t, "register_complete")
    wallet = registered & (rng.random(n) < P.P_WALLET_AT_SIGNUP)
    emit(wallet, complete_t + rng.uniform(3, 15, n) * SEC, "wallet_created")

    return {
        "registered": registered, "complete_t": complete_t, "wallet_at_signup": wallet,
        "otp_fail": n_fail, "affected": affected, "otp_requested": requested, "otp_verified": verified,
        "events": {"user_idx": np.concatenate(ev_user), "t": np.concatenate(ev_t),
                   "name": np.concatenate(ev_name), "err": np.concatenate(ev_err)},
    }
