"""交付物（看板 / Excel / 报告 / README）额外需要的关键数字，以及它们"住在哪张表的哪一行哪一列"。

背景：
    交付物只从 outputs/tables/key_numbers.csv 取数。专题分析登记的数字（key_number_specs.py）覆盖了五个专题，
    但交付物还要几类数字：看板首屏 KPI（最近一周 WATU、D1/D30……）、Excel 回本模型的输入（每个渠道每个月的
    活跃率和每活跃用户净手续费）、召回计算器的输入（每层人数、人均增量毛手续费）、Excel 算出的回本月份等。
    这里用和专题分析完全相同的 KeySpec 写法登记它们：数字永远是从来源表"按行按列"读出来的，测试会再读一遍核对。

分两批写入（run_all.py 的顺序）：
    INPUT_SPECS：notebook 跑完后写入（看板 KPI 表、按月 LTV 表、实验/事故的补充数字）；
    EXCEL_SPECS：Excel 生成并通过交叉校验后写入（回本月份、12 个月 LTV/CAC、校验项数）。
"""
from src.analysis.ltv_curve import N_MONTHS
from src.common.key_numbers import KeySpec

T = "outputs/tables/"
# (渠道原名, key_numbers 里的简称, 中文名)。顺序 = notebook 02 的 LTV90/CAC 排名，Excel 和看板都按这个顺序
CHANNELS = [("referral", "referral", "邀请"), ("kol", "kol", "KOL"), ("app_store_search", "app_store", "应用商店搜索"),
            ("airdrop_campaign", "airdrop", "空投活动"), ("paid_social", "paid_social", "社媒投放")]
TIERS = [("high", "高价值"), ("mid", "中价值"), ("low", "低价值")]


def _s(metric, table, column, where=None, unit="", note=""):
    return KeySpec(metric, T + table, column, where or {}, unit, note)


# ---------------- 看板首屏 KPI（src/dashboard/kpis.py 从 SQL 结果表挑出来） ----------------
_K = "dashboard_kpis.csv"
_KPI_UNITS = {"watu_last_week": ("人", "北极星：最近一个完整周的 WATU（周活跃交易用户）"),
              "watu_prev_week": ("人", "上一个完整周的 WATU"),
              "watu_wow_change_pct": ("%", "WATU 周环比"),
              "watu_first_full_week": ("人", "第一个完整周的 WATU（起点）"),
              "wau_last_week": ("人", "最近一个完整周的 WAU"),
              "watu_to_wau_last_week": ("比例", "最近一个完整周 WATU / WAU"),
              "net_fee_last_week": ("USD", "最近一个完整周净手续费收入"),
              "net_fee_per_watu_last_week": ("USD/人", "最近一个完整周每个 WATU 的净手续费"),
              "registered_users": ("人", "半年内完成注册的用户数"),
              "d1_retention_all": ("比例", "全体注册用户 D1 留存"),
              "d7_retention_all": ("比例", "全体注册用户 D7 留存"),
              "d30_retention_all": ("比例", "全体注册用户 D30 留存"),
              "funnel_started": ("人", "激活漏斗：开始注册人数（7 天窗口观察满）"),
              "funnel_start_to_deposit": ("比例", "开始注册 → 7 天内首充"),
              "funnel_wallet_to_deposit": ("比例", "建好钱包 → 首充（漏斗里流失最多的一步）"),
              "funnel_start_to_trade": ("比例", "开始注册 → 7 天内首笔交易"),
              "dau_max": ("人", "半年内单日 DAU 最高值")}
INPUT_SPECS = [_s("kpi_watu_last_week_start", _K, "week_start", {"kpi": "watu_last_week"}, "日期",
                  "最近一个完整周的周一（UTC）")]
INPUT_SPECS += [_s(f"kpi_{k}", _K, "value", {"kpi": k}, unit, note) for k, (unit, note) in _KPI_UNITS.items()]

# ---------------- Excel 回本模型的输入：每个渠道 × 第 1~3 个月 ----------------
_M, _LTV = "ltv_monthly_by_channel.csv", "channel_ltv_cac_90d.csv"
for _ch, _short, _cn in CHANNELS:
    if _short in ("app_store", "referral"):        # 其余三个渠道的 CAC / LTV90 已登记
        INPUT_SPECS += [
            _s(f"cac_{_short}", _LTV, "cac_per_registered_usd", {"channel": _ch}, "USD/人",
               f"{_ch}：每个注册用户的 CAC（90 天 cohort）"),
            _s(f"ltv90_{_short}", _LTV, "ltv_per_registered_usd", {"channel": _ch}, "USD/人", f"{_ch}：90 天人均净手续费"),
            _s(f"d30_{_short}", _LTV, "d30_retention", {"channel": _ch}, "比例", f"{_ch}：D30 留存"),
        ]
    for _m in range(1, N_MONTHS + 1):
        INPUT_SPECS += [
            _s(f"ltv_ret_m{_m}_{_short}", _M, "retention", {"channel": _ch, "month": _m}, "比例",
               f"{_ch}：注册后第 {_m} 个月（每月 30 天）打开过 App 的比例"),
            _s(f"ltv_fee_active_m{_m}_{_short}", _M, "net_fee_per_active_usd", {"channel": _ch, "month": _m}, "USD/人",
               f"{_ch}：第 {_m} 个月每个活跃用户的净手续费"),
        ]

# ---------------- 召回计算器的输入：每层人数、人均增量毛手续费 ----------------
_EF, _EC = "exp_tier_effects.csv", "exp_economics_14d.csv"
for _t, _cn in TIERS:
    INPUT_SPECS += [
        _s(f"exp_tier_n_treatment_{_t}", _EF, "n_treatment", {"value_tier": _t}, "人", f"{_t}：实验组人数"),
        _s(f"exp_tier_n_control_{_t}", _EF, "n_control", {"value_tier": _t}, "人", f"{_t}：对照组人数"),
        _s(f"exp_incr_gross_fee_per_treated_{_t}", _EC, "incr_gross_fee_per_treated_usd", {"value_tier": _t}, "USD/人",
           f"{_t}：14 天人均增量毛手续费（未扣券）。点估计，只用来演示计算器；收入端 CI 见 exp_incr_net_fee_*"),
    ]

# ---------------- 报告"与真值对照"一节需要、但专题分析没登记的数字 ----------------
_GI = "gt_eval_incident_impact.csv"
INPUT_SPECS += [
    _s("incident_app_version", "incident_detection.csv", "app_version", {}, "版本", "下钻定位到的版本号"),
    _s("incident_error_code", "incident_detection.csv", "error_code", {}, "错误码", "事故窗口新出现的错误码"),
    _s("gt2_true_completion_rate_window", _GI, "truth", {"metric": "completion_rate_window"}, "比例",
       "真值：事故窗口注册完成率"),
    _s("gt2_true_d1_registered_window", _GI, "truth", {"metric": "d1_per_registered_window"}, "比例",
       "真值：事故窗口注册成功者 D1"),
    _s("gt2_true_d1_registered_baseline", _GI, "truth", {"metric": "d1_per_registered_baseline"}, "比例",
       "真值：基线注册成功者 D1"),
    _s("gt1_true_naive_gap_pp", "gt_eval_activation.csv", "truth", {"quantity": "naive_gap_pp"}, "pp",
       "真值：aha 组与其他人的直接 D30 差距"),
]

# ---------------- Excel 生成后写入：回本模型的结果（外推部分是假设）与交叉校验 ----------------
_ES, _EX = "excel_ltv_summary.csv", "excel_crosscheck_summary.csv"
EXCEL_SPECS = []
for _ch, _short, _cn in CHANNELS:
    EXCEL_SPECS += [
        _s(f"excel_decay_{_short}", _ES, "monthly_decay", {"channel": _ch}, "比例",
           f"{_ch}：第 4 个月起活跃率的月衰减（默认 = 第 3 月 ÷ 第 2 月活跃率，外推假设）"),
        _s(f"excel_ltv12_cac_{_short}", _ES, "ltv12_to_cac", {"channel": _ch}, "倍",
           f"{_ch}：12 个月 LTV / CAC。第 4 个月起是外推（假设），不是实测"),
        _s(f"excel_payback_month_{_short}", _ES, "payback_month", {"channel": _ch}, "月",
           f"{_ch}：累计 LTV ≥ CAC 的月份。≤ 3 为实测窗口内回本；> 3 依赖外推假设"),
    ]
EXCEL_SPECS += [
    _s("excel_crosscheck_n_checks", _EX, "value", {"metric": "n_checks"}, "项", "交叉校验页的检查项数"),
    _s("excel_crosscheck_n_consistent", _EX, "value", {"metric": "n_consistent"}, "项",
       "Excel 公式结果 = Python 参考模型结果的项数（相对误差 ≤ 1e-9）"),
    _s("excel_crosscheck_n_linked", _EX, "value", {"metric": "n_linked"}, "项",
       "其中能对上 notebook 分析结果（key_numbers）的项数（输入四舍五入到 6 位小数，相对误差 ≤ 1e-4）"),
]

DELIVERABLE_SPECS = INPUT_SPECS + EXCEL_SPECS
