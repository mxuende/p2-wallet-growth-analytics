"""Excel 增长模型的 Python 参考版本：同样的输入，用 Python 再算一遍，用来核对 Excel 公式。

背景：
    Excel 是给市场/运营同事改着玩的（改 CAC、改留存、改人数），公式写错一个格子，结论就全错，
    而且很难发现。所以每个结果都用 Python 独立算一遍（本文件），和 Excel 公式的结果逐项比较
    （formula_eval.py 读 .xlsx 里真实的公式来算）。两边不一致 → 生成时直接报错，不能交付。

两个模型：
1. 渠道 LTV 回本：活跃率曲线 × 每活跃用户月净手续费 → 累计 LTV → 第几个月回本。
   前 3 个月是实测（来自 ltv_monthly_by_channel.csv），之后按"第 3 月 × 衰减^(m−3)"外推——外推是假设。
2. 召回 ROI：目标人数 × 回流提升 → 增量回流人数；人均券成本 → 每多召回 1 人花多少券钱；和 CAC 比较。
   收入端（增量手续费）是点估计、95% CI 含 0，只用来演示怎么算，不能据此说券赚钱。

model_inputs() 从 key_numbers.csv 取全部输入：Excel 的黄色格子和这里的输入是同一批数字。
"""
from src.analysis.deliverable_specs import CHANNELS, TIERS
from src.analysis.ltv_curve import N_MONTHS

HORIZON_MONTHS = 12          # 回本模型看 12 个月：前 3 个月实测，后 9 个月外推
NOT_PAID_BACK = "12 个月内未回本"
PLANS = {"A": {"high": 1, "mid": 1, "low": 0},   # 方案 A：只发高/中价值层（notebook 05 的建议）
         "B": {"high": 1, "mid": 1, "low": 1}}   # 方案 B：三层全发


def model_inputs(values):
    """从 key_numbers 的 {指标: 值} 取出两个模型的全部输入。"""
    ltv = {}
    for ch, short, cn in CHANNELS:
        ltv[ch] = {"short": short, "cn": cn, "cac": values[f"cac_{short}"],
                   "ret": [values[f"ltv_ret_m{m}_{short}"] for m in range(1, N_MONTHS + 1)],
                   "fee": [values[f"ltv_fee_active_m{m}_{short}"] for m in range(1, N_MONTHS + 1)]}
    recall = {}
    for t, cn in TIERS:
        recall[t] = {"cn": cn,
                     # 每波目标人数默认 = 本次实验该层的全部入组人数（实验组 + 对照组），即"同等规模一波"
                     "n": values[f"exp_tier_n_treatment_{t}"] + values[f"exp_tier_n_control_{t}"],
                     "uplift_pp": values[f"exp_uplift_{t}"],
                     "cost_per_target": values[f"exp_cost_per_treated_{t}"],
                     "gross_per_target": values[f"exp_incr_gross_fee_per_treated_{t}"]}
    return {"ltv": ltv, "recall": recall,
            "cac_app_store": values["cac_app_store"], "cac_paid_social": values["cac_paid_social"]}


def ltv_model(cac, ret, fee, decay=None, horizon=HORIZON_MONTHS):
    """一个渠道的回本模型。decay=None 时用"第 3 月活跃率 ÷ 第 2 月活跃率"作为之后每个月的衰减。"""
    n_obs = len(ret)
    if decay is None:
        decay = ret[-1] / ret[-2] if ret[-2] > 0 else 0.0
    retention = [ret[m - 1] if m <= n_obs else ret[-1] * decay ** (m - n_obs) for m in range(1, horizon + 1)]
    fee_curve = [fee[m - 1] if m <= n_obs else fee[-1] for m in range(1, horizon + 1)]
    cum, total = [], 0.0
    for r, f in zip(retention, fee_curve):
        total += r * f
        cum.append(total)
    payback = next((m for m, c in enumerate(cum, start=1) if c >= cac), None)
    return {"decay": decay, "retention": retention, "fee": fee_curve, "cum_ltv": cum,
            "ltv_obs": cum[n_obs - 1], "ltv_obs_to_cac": cum[n_obs - 1] / cac if cac > 0 else None,
            "ltv_horizon": cum[-1], "ltv_horizon_to_cac": cum[-1] / cac if cac > 0 else None,
            "payback_month": payback if payback is not None else NOT_PAID_BACK}


def recall_tier(n, uplift_pp, cost_per_target, gross_per_target, cac_app_store, cac_paid_social):
    """召回计算器的一层：增量回流、券成本、每多召回 1 人的券成本、打平 CAC 所需提升、14 天增量手续费。"""
    incr = n * uplift_pp / 100
    coupon = n * cost_per_target
    gross = n * gross_per_target
    return {"incremental_returners": incr, "coupon_cost": coupon,
            "cost_per_returner": coupon / incr if incr > 0 else None,
            "breakeven_uplift_vs_app_store_pp": cost_per_target / cac_app_store * 100,
            "breakeven_uplift_vs_paid_social_pp": cost_per_target / cac_paid_social * 100,
            "incr_gross_fee": gross, "incr_net_fee": gross - coupon,
            "roi": (gross - coupon) / coupon if coupon > 0 else None}


def recall_model(inputs, plans=PLANS):
    """三层的结果 + 两个方案的汇总（方案里 1 = 发券，0 = 不发）。"""
    tiers = {t: recall_tier(v["n"], v["uplift_pp"], v["cost_per_target"], v["gross_per_target"],
                            inputs["cac_app_store"], inputs["cac_paid_social"])
             for t, v in inputs["recall"].items()}
    summary = {}
    for name, flags in plans.items():
        incr = sum(flags[t] * tiers[t]["incremental_returners"] for t in tiers)
        cost = sum(flags[t] * tiers[t]["coupon_cost"] for t in tiers)
        summary[name] = {"users": sum(flags[t] * inputs["recall"][t]["n"] for t in tiers),
                         "incremental_returners": incr, "coupon_cost": cost,
                         "cost_per_returner": cost / incr if incr > 0 else None,
                         "incr_net_fee": sum(flags[t] * tiers[t]["incr_net_fee"] for t in tiers)}
    return tiers, summary
