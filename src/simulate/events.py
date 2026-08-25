"""把模拟出的"会话 + 行为 + 推送"拼成 events 埋点表。

背景：真实 App 的埋点表就是一张又长又窄的事件流水（谁、什么时候、做了什么、在哪个版本/会话里、
有没有报错）。这里负责：给会话编号、把每个行为挂到它所在的会话、生成推送事件、计算每条事件发生时
用户装的是哪个版本（老用户升级有延迟），最后按时间排序编 event_id。
"""
import numpy as np
import pandas as pd

from src.simulate import params as P
from src.simulate.incidents import EPOCH, OS_NAMES, version_index

# 事件名（顺序 = 同一秒内的排序优先级，例如点推送 → 打开 App → 后续行为）
EVENT_NAMES = [
    "push_received", "push_clicked", "app_open", "register_start", "otp_sent", "otp_verified",
    "register_complete", "wallet_created", "biometric_enabled", "backup_completed", "connect_dapp",
    "deposit", "swap", "bridge", "earn_subscribe", "transfer_out", "withdraw",
]
EV = {name: i for i, name in enumerate(EVENT_NAMES)}
_codes = [c for spec in (P.OTP_ERRORS_EMAIL, P.OTP_ERRORS_PHONE, P.OTP_ERRORS_BUG) for c in spec[0]]
_codes += [c for reasons in P.FAIL_REASONS.values() for c in reasons]
ERROR_CODES = [None] + list(dict.fromkeys(_codes))      # 0 号 = 没有错误
ERR = {name: i for i, name in enumerate(ERROR_CODES)}
# (用户, 秒) 合成一个整数键 = 用户下标 × 2^25 + 秒（模拟期不到 2^24 秒，不会进位）。
# 按这个键排序后，同一用户的会话连续、且按时间排列，就能用 np.searchsorted 二分查找
# "某用户某一刻之前最近的会话"，对几百万条事件一次性完成，代替逐用户的 Python 循环。
KEY_SHIFT = np.int64(2**25)


def to_sec(t_days):
    return np.round(np.asarray(t_days) * 86400).astype(np.int64)


def sec_to_ts(sec):
    return (EPOCH + sec.astype("timedelta64[s]")).astype("datetime64[us]")


def build_sessions(u, rec_sessions):
    """所有会话 = 每个注册尝试者的注册会话 + 模拟期内每个活跃日的会话。按时间先后编 session_id。"""
    user = np.concatenate([np.arange(len(u)), rec_sessions["user_idx"]])
    sec = np.concatenate([to_sec(u["reg_t"].to_numpy()), to_sec(rec_sessions["t"])])
    sid = np.empty(len(user), np.int64)
    sid[np.lexsort((user, sec))] = np.arange(1, len(user) + 1)
    by_user = np.lexsort((sec, user))
    return {"user": user, "sec": sec, "sid": sid,
            "key_sorted": user[by_user] * KEY_SHIFT + sec[by_user], "sid_sorted": sid[by_user]}


def session_of(sessions, user, sec):
    """每条事件属于"该用户在这一刻之前最近开始的那个会话"。"""
    j = np.searchsorted(sessions["key_sorted"], user * KEY_SHIFT + sec, side="right") - 1
    return sessions["sid_sorted"][j]


def push_events(seed, u, registered, n_days, sessions):
    """运营推送：只发给"截至推送当天 App 还装着"的用户 —— 推送日之前 PUSH_INSTALLED_DAYS 天内打开过 App。
    这里只能用推送当天以前的信息；如果用"整个模拟期的最后活跃日"判断，长期沉睡后会回来的人
    就会提前收到推送，推送和回流之间出现虚假的相关（未来信息泄漏）。
    满足条件的用户每天以 PUSH_DAILY_P 概率收到一条；当天推送之后恰好有会话的，以 PUSH_CLICK_P 记为
    "点推送打开"。推送本身不改变活跃概率（简化）。"""
    rng = np.random.default_rng([seed, 5])
    start = u["reg_day"].to_numpy() + 1
    length = np.where(registered, np.clip(n_days - start, 0, None), 0)
    user = np.repeat(np.arange(len(u)), length)
    day = start[user] + np.arange(len(user)) - np.repeat(np.cumsum(length) - length, length)
    keep = rng.random(len(user)) < P.PUSH_DAILY_P
    user, day = user[keep], day[keep]
    sec = to_sec(day + 0.5 + rng.uniform(-0.1, 0.1, len(day)))       # 中午前后发送
    # 截至推送日 0 点，这个用户最近一次会话在哪天？会话按 (用户, 秒) 合成的整数键排好序，
    # 用二分查找（searchsorted）一次性给所有候选推送找到答案，不需要逐用户循环。
    # 推送从注册次日开始，而每人在注册日都有一个注册会话，所以 j 一定落在同一用户自己的会话上。
    j = np.searchsorted(sessions["key_sorted"], user * KEY_SHIFT + day * 86400, side="left") - 1
    last_day = (sessions["key_sorted"][j] % KEY_SHIFT) // 86400
    installed = day - last_day <= P.PUSH_INSTALLED_DAYS
    user, day, sec = user[installed], day[installed], sec[installed]
    key = user * KEY_SHIFT + sec
    j = np.minimum(np.searchsorted(sessions["key_sorted"], key, side="left"),
                   len(sessions["key_sorted"]) - 1)
    next_key = sessions["key_sorted"][j]
    same_day = (next_key // KEY_SHIFT == user) & ((next_key % KEY_SHIFT) // 86400 == day)
    clicked = same_day & (next_key >= key) & (rng.random(len(user)) < P.PUSH_CLICK_P)
    return ({"user": user, "sec": sec},
            {"user": user[clicked], "sec": next_key[clicked] % KEY_SHIFT})


def build_events(u, signup_ev, rec, sessions, pushes, exp_push, lookup):
    """拼接所有事件 → 计算版本 → 按时间排序 → DataFrame。"""
    push_rcv, push_clk = pushes
    parts = [  # (用户下标, 秒, 事件编码, 错误码, 是否属于会话)
        (sessions["user"], sessions["sec"], EV["app_open"], 0, True),
        (signup_ev["user_idx"], to_sec(signup_ev["t"]), signup_ev["name"], signup_ev["err"], True),
        (rec["user_idx"], to_sec(rec["t"]), rec["name"], rec["err"], True),
        (push_rcv["user"], push_rcv["sec"], EV["push_received"], 0, False),
        (exp_push["user"], exp_push["sec"], EV["push_received"], 0, False),
        (push_clk["user"], push_clk["sec"], EV["push_clicked"], 0, True),
    ]
    user = np.concatenate([p[0] for p in parts]).astype(np.int64)
    sec = np.concatenate([p[1] for p in parts])
    name = np.concatenate([np.broadcast_to(p[2], len(p[0])) for p in parts]).astype(np.int16)
    err = np.concatenate([np.broadcast_to(p[3], len(p[0])) for p in parts]).astype(np.int16)
    in_session = np.concatenate([np.full(len(p[0]), p[4]) for p in parts])

    sid = np.where(in_session, session_of(sessions, user, sec), 0)
    sid[:len(sessions["sid"])] = sessions["sid"]                    # 第一段就是 app_open = 会话本身
    order = np.lexsort((name, user, sec))
    user, sec, name, err, sid, in_session = (a[order] for a in (user, sec, name, err, sid, in_session))

    # 版本：注册时装的是当时最新版；之后每个用户按自己的"升级延迟"跟进新版本
    os_code = u["os"].to_numpy()[user]
    t_days = sec / 86400
    vidx = version_index(lookup, os_code, t_days - u["upgrade_lag"].to_numpy()[user])
    vidx = np.maximum(vidx, u["ver_idx"].to_numpy()[user])
    version = np.empty(len(user), dtype=object)
    for code, (_, versions) in lookup.items():
        m = os_code == code
        version[m] = versions[vidx[m]]

    return pd.DataFrame({
        "event_id": np.arange(1, len(user) + 1, dtype=np.int64),
        "user_id": u["user_id"].to_numpy()[user],
        "event_ts": sec_to_ts(sec),
        "event_name": pd.Series(np.array(EVENT_NAMES, dtype=object)[name], dtype="str"),
        "app_version": pd.Series(version, dtype="str"),
        "device_os": pd.Series(np.array(OS_NAMES, dtype=object)[os_code], dtype="str"),
        "session_id": pd.Series(sid, dtype="Int64").where(in_session),  # push_received 不属于会话
        "error_code": pd.Series(np.array(ERROR_CODES, dtype=object)[err], dtype="str"),
    })
