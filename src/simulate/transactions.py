"""链上交易的细节：走哪条链、什么代币、收多少服务费、付多少 gas、会不会失败。

背景：
- 收入口径：fee_usd 只记 Aurora 收的服务费（兑换 0.85%、跨链 0.25% 最低 $1），这是公司毛收入；
  召回券抵扣的部分记在 coupon_discount_usd，净收入 = fee_usd - coupon_discount_usd；
  gas_usd 是用户付给区块链网络的成本，不是收入。L2（arbitrum/base）上由 Aurora 代付 gas（gas_sponsored）。
- 流失驱动（GT4）：小额交易在以太坊拥堵日会遇到"手续费冲击"（费用占金额 ≥3%）；跨链有一定失败率，
  失败的体验会永久降低用户的投入度。这两类体验在 actions.py 里计入用户状态。
"""
import numpy as np
import pandas as pd

from src.simulate import params as P
from src.simulate.events import ERR, ERROR_CODES, sec_to_ts, to_sec

TX_TYPES = ["deposit", "withdraw", "transfer_out", "swap", "bridge", "earn_subscribe", "earn_redeem"]
TX = {name: i for i, name in enumerate(TX_TYPES)}
TOKENS = list(dict.fromkeys(t for c in P.CHAINS for t in P.CHAIN_TOKENS[c]))
_TOKEN_TABLE = np.full((len(P.CHAINS), 3), -1)
_TOKEN_COUNT = np.array([len(P.CHAIN_TOKENS[c]) for c in P.CHAINS])
for _i, _c in enumerate(P.CHAINS):
    _TOKEN_TABLE[_i, :_TOKEN_COUNT[_i]] = [TOKENS.index(t) for t in P.CHAIN_TOKENS[_c]]
_CHAIN_CUM = np.cumsum(P.CHAIN_P)
_SPONSORED = np.array([c in P.SPONSORED_CHAINS for c in P.CHAINS])
GAS_KINDS = {"swap", "bridge", "transfer_out", "withdraw"}       # 需要用户自己上链的交易
SPONSOR_KINDS = {"swap", "bridge", "transfer_out"}               # paymaster 只代付这几类


def draw_tx(kind, d, amount, u_chain, u_token, z_gas, u_fail, gas_mult):
    """给一批同类型交易抽取细节。所有输入都是等长数组（一行 = 一笔候选交易）。"""
    chain = np.minimum(np.searchsorted(_CHAIN_CUM, u_chain * _CHAIN_CUM[-1], side="right"),
                       len(P.CHAINS) - 1)
    token = _TOKEN_TABLE[chain, (u_token * _TOKEN_COUNT[chain]).astype(int)]
    sponsored = _SPONSORED[chain] & (kind in SPONSOR_KINDS)
    if kind in GAS_KINDS:
        gas = P.GAS_MEDIAN_USD[chain] * gas_mult[d, chain] * np.exp(P.GAS_TX_SIGMA * z_gas)
        gas = np.where(sponsored, 0.0, np.round(gas, 4))
    else:
        gas = np.zeros(len(chain))
    fail_p = P.BRIDGE_FAIL_P[chain] if kind == "bridge" else np.full(len(chain), P.FAIL_P.get(kind, 0.0))
    if kind == "transfer_out":                    # 转出失败的原因是 gas 不足；gas 被代付时不会发生
        fail_p = np.where(sponsored, 0.0, fail_p)
    failed = u_fail < fail_p
    # 小技巧：失败时 u_fail < fail_p，所以 u_fail/fail_p 仍是 [0,1) 上的均匀数，可以复用来挑选失败原因。
    # 这样不用再多抽一组随机数，也就不会改变"每人每天抽同样一组骰子"的约定（反事实模拟依赖它）
    reasons = P.FAIL_REASONS.get(kind, [None])
    pick = np.minimum((u_fail / np.maximum(fail_p, 1e-12) * len(reasons)).astype(int), len(reasons) - 1)
    reason = np.where(failed, np.array([ERR[r] for r in reasons])[pick], 0)
    if kind == "swap":
        fee = P.SWAP_FEE_RATE * amount
    elif kind == "bridge":
        fee = np.maximum(P.BRIDGE_FEE_MIN, P.BRIDGE_FEE_RATE * amount)
    else:
        fee = np.zeros(len(chain))
    fee = np.where(failed, 0.0, np.round(fee, 4))                # 失败不收服务费，但 gas 已经花掉
    return {"chain": chain, "token": token, "fee": fee, "gas": gas, "sponsored": sponsored,
            "failed": failed, "reason": reason}


def is_fee_shock(amount, txd):
    """手续费冲击：用户实际付出的总费用（服务费 - 券抵扣 + gas）≥ 金额的 3% 且 ≥ $1.5。"""
    cost = txd["fee"] - txd.get("discount", 0.0) + txd["gas"]
    return (cost >= P.FEE_SHOCK_MIN_USD) & (cost >= P.FEE_SHOCK_RATIO * np.maximum(amount, 1e-9))


def build_transactions(rec_tx, user_ids):
    """把模拟循环记录的交易拼成 transactions 表，按时间排序后编 tx_id。"""
    sec = to_sec(rec_tx["t"])
    order = np.lexsort((rec_tx["kind"], rec_tx["user_idx"], sec))
    g = {k: v[order] for k, v in rec_tx.items()}
    sec = sec[order]
    return pd.DataFrame({
        "tx_id": np.arange(1, len(sec) + 1, dtype=np.int64),
        "user_id": user_ids[g["user_idx"]],
        "tx_ts": sec_to_ts(sec),
        "tx_type": pd.Series(np.array(TX_TYPES, dtype=object)[g["kind"]], dtype="str"),
        "chain": pd.Series(np.array(P.CHAINS, dtype=object)[g["chain"]], dtype="str"),
        "token": pd.Series(np.array(TOKENS, dtype=object)[g["token"]], dtype="str"),
        "amount_usd": np.round(g["amount"], 2),
        "fee_usd": np.round(g["fee"], 4),
        "gas_usd": np.round(g["gas"], 4),
        "coupon_discount_usd": np.round(g["discount"], 4),
        "gas_sponsored": g["sponsored"].astype(bool),
        "status": pd.Series(np.where(g["failed"], "failed", "success"), dtype="str"),
        "fail_reason": pd.Series(np.array(ERROR_CODES, dtype=object)[g["reason"]], dtype="str"),
    })
