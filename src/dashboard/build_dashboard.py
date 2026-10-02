"""生成单文件 BI 看板 dashboard/index.html：数据以 JSON 内嵌，原生 JS + 内联 SVG，没有任何外部依赖。

背景：
    增长团队每天要看同一组问题：北极星涨没涨？新用户卡在漏斗哪一步？哪个 cohort 留存掉了？哪个渠道不回本？
    有没有版本事故？召回值不值？这个看板把它们放在一页，双击 index.html 就能在浏览器打开（Windows 上 file:// 也行），
    不需要装 BI 软件、不需要联网——作品集的读者点开就能看。

数字从哪来（和报告、README、Excel 同一个来源）：
    - KPI 卡片和每张图上方的结论文字：只从 outputs/tables/key_numbers.csv 取数（TEXTS 是带占位符的模板，
      测试会检查模板里没有手打的数字）；
    - 图里的明细（每周 WATU、每天 DAU、漏斗、留存、渠道、监控、实验）：直接来自对应的结果表 outputs/tables/*.csv。

页面结构在 template.html，样式在 dashboard.css，画图代码在 dashboard.js；本文件把它们和数据拼成一个文件。
用法：python -m src.dashboard.build_dashboard（run_all.py 会调用 write_dashboard()）。
"""
import json
import math
from pathlib import Path

import pandas as pd

import config
from src.analysis.deliverable_specs import CHANNELS, TIERS
from src.common.key_numbers import load_key_values
from src.report.render_docs import render

HERE = Path(__file__).resolve().parent
DASHBOARD_PATH = config.ROOT / "dashboard" / "index.html"
FUNNEL_CN = {"register_start": "开始注册", "otp_verified": "验证码通过", "register_complete": "完成注册",
             "wallet_created": "创建钱包", "first_deposit": "首充", "first_trade": "首笔交易"}
METRIC_CN = {"completion_rate": "注册完成率", "d1_per_start": "D1 活跃 / 开始注册"}

# 结论文字模板：数字一律写成 {key_numbers 指标名:格式}（与报告同一套 render()，手打的数字会被测试拦下）
TEXTS = {
    "subtitle": "模拟期 2026-01-01 至 2026-06-30（UTC）· 最近一个完整周从 {kpi_watu_last_week_start} 开始 · "
                "金额一律美元 · 所有 KPI 和结论数字来自 outputs/tables/key_numbers.csv",
    "notice": "Aurora Wallet 是虚构产品，这里的用户、交易、实验全部由模拟器生成，并预埋了带标准答案（真值）的问题，"
              "用来检验分析方法能不能找出它们。看板上的数字都是分析方法的估计值，不是真值，也不是任何真实公司的业务数据。",
    "weekly": "北极星 WATU 从第一个完整周的 {kpi_watu_first_full_week:,} 人涨到最近一周的 {kpi_watu_last_week:,} 人"
              "（WATU/WAU = {kpi_watu_to_wau_last_week:.1%}）。{market_shock_start} 那周的凹陷是币价大跌，不是产品问题。",
    "daily": "币价大跌周 DAU 比前 14 天日均低 {market_shock_dau_change_pct!m:.0f}%，而且所有分组一起跌"
             "（{market_shock_sig_drop_share:.0%} 的分组显著下降）= 外部冲击；{incident_detect_start} 起的版本事故只伤到"
             "一个格子，在全站 DAU 上几乎看不出来——所以要按格子监控。",
    "funnel": "开始注册的 {kpi_funnel_started:,} 人里，{kpi_funnel_start_to_deposit:.1%} 在 7 天内完成首充、"
              "{kpi_funnel_start_to_trade:.1%} 完成首笔交易。流失最多的一步是「创建钱包 → 首充」"
              "（只有 {kpi_funnel_wallet_to_deposit:.1%} 转化），新手引导应该优先解决它。",
    "retention": "全体注册用户（所有 cohort 合计）D1 {kpi_d1_retention_all:.1%}（口径与版本事故里「注册成功者 D1」不同，两者数值接近只是巧合）、D7 {kpi_d7_retention_all:.1%}、D30 {kpi_d30_retention_all:.1%}。"
                 "D1 最低的是 {market_shock_start} 那周注册的人（币价大跌）；版本事故只影响 Android 手机号注册，"
                 "在周 cohort 上被稀释，要靠下方的分格子监控才能第一天发现。",
    "channels": "看满 90 天：邀请 {ltv90_cac_referral:.2f}、KOL {ltv90_cac_kol:.2f}、应用商店 {ltv90_cac_app_store:.2f}、"
                "空投 {ltv90_cac_airdrop:.2f}，社媒投放只有 {ltv90_cac_paid_social:.2f}（没回本）。"
                "只看 30 天窗口所有渠道都低于回本线、排名也不同——预算决策要用看满 90 天的 cohort。",
    "channels_caveat": "LTV 只算注册后 90 天的净手续费（扣券），只含 {channel_cohort_cutoff} 及以前注册、窗口看满的人；"
                       "这是平均回报，不是再多投一美元的边际回报（挪预算的盈亏平衡折扣是 {budget_break_even_efficiency:.0%}）。",
    "quality": "空投 CAC 最低（${cac_airdrop:.2f}），但 D30 只有 {d30_airdrop:.1%}；充值者里 {quick_cashout_airdrop:.1%} "
               "充了很快又几乎全部提走（快进快出），{gone_after_d7_airdrop:.1%} 注册一周后就再没打开。KOL 量小但 D30 {d30_kol:.1%}。",
    "quality_caveat": "「快进快出」和「一次性用户」只是羊毛用户的痕迹，不等于女巫账户，需要设备/资金关联数据确认。",
    "monitor": "Android / 手机号注册从 {incident_detect_start} 到 {incident_detect_end} 连续告警 {incident_alert_days} 天"
               "（v{incident_app_version}，新错误码 {incident_error_code}），注册完成率 {incident_completion_rate_baseline:.1%} → "
               "{incident_completion_rate_window:.1%}，少了约 {incident_lost_d1_users:.0f} 个 D1 活跃新用户"
               "（95% CI {incident_lost_d1_users_ci_low:.0f}–{incident_lost_d1_users_ci_high:.0f}）。其他三个格子没有持续告警。",
    "monitor_caveat": "按累计 3 个告警日规则确认后回滚，可避免 {incident_avoidable_share_3day_rule:.1%} 的损失；"
                      "加「单日 z ≤ −6 立即呼叫值班」的快速通道可避免 {incident_avoidable_share_fast_path:.1%}"
                      "（事故之外 {incident_checks_outside} 次历史检查里误报 {incident_fast_path_false_alarms} 次）。"
                      "快速通道的阈值是按正态尾部概率事先定的，不是对着这次事故调出来的。上表的告警段来自 notebook 01 的 z 检验规则（与图中 SQL 监控查询的规则不同）。",
    "uplift": "推送 + 券让高价值层 14 天回流 +{exp_uplift_high:.1f}pp（95% CI {exp_uplift_high_ci_low:.1f}~"
              "{exp_uplift_high_ci_high:.1f}）、中价值层 +{exp_uplift_mid:.1f}pp（{exp_uplift_mid_ci_low:.1f}~"
              "{exp_uplift_mid_ci_high:.1f}）；低价值层 +{exp_uplift_low:.1f}pp，CI 含 0。"
              "提升属于「推送 + 券」的组合（没有只推送组），不能全部归给券。",
    "cost": "中价值层每多召回 1 人的券成本 ${exp_cost_per_incr_returner_mid:.2f}，远低于付费渠道 CAC；高价值层 "
            "${exp_cost_per_incr_returner_high:.2f}，介于应用商店（${cac_app_store:.2f}）和社媒投放（${cac_paid_social:.2f}）之间。",
    "cost_caveat": "只算券钱，不含推送和运营成本；回流者的长期价值未经验证，不能和新用户 CAC 直接划等号。"
                   "收入端 14 天增量净手续费是点估计、CI 含 0（高价值层 {exp_incr_net_fee_high_ci_low:.2f} ~ "
                   "{exp_incr_net_fee_high_ci_high:.2f} USD/人），所以不能说券赚钱；拉新预算要不要挪给召回，等 holdout 读数。",
    "footer_1": "数据：src/simulate/ 模拟的 {kpi_registered_users:,} 个注册用户、半年行为；SQL 结果见 outputs/tables/sql_*.csv，"
                "专题分析见 notebooks/ 目录，结论见 report/钱包增长专题分析报告.md。",
    "footer_2": "真值（标准答案）只在 notebook 最后的「与真值对照」一节读取，看板不展示真值。看板由 python run_all.py 重新生成。",
}


def _clean(value):
    """JSON 不认 NaN：缺失值写成 null；numpy 数字转成 Python 数字。"""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return value.item() if hasattr(value, "item") else value


def _records(df, columns=None):
    df = df if columns is None else df[columns]
    return [{k: _clean(v) for k, v in row.items()} for row in df.to_dict("records")]


def _table(name):
    return pd.read_csv(config.TABLES_DIR / name, encoding="utf-8")


def kpi_cards(v):
    """KPI 卡片：value 必须原样等于 key_numbers 的值（测试核对），格式化交给页面。"""
    week = v["kpi_watu_last_week_start"]
    return [
        {"metric": "kpi_watu_last_week", "value": v["kpi_watu_last_week"], "fmt": "int", "hero": True,
         "label": f"北极星 WATU（{week} 那周）", "delta": v["kpi_watu_wow_change_pct"], "delta_label": "周环比",
         "note": "周活跃交易用户：当周至少完成 1 笔成功的主动资金操作"},
        {"metric": "kpi_wau_last_week", "value": v["kpi_wau_last_week"], "fmt": "int", "label": "WAU（同一周）"},
        {"metric": "kpi_registered_users", "value": v["kpi_registered_users"], "fmt": "int", "label": "累计注册用户"},
        {"metric": "kpi_d1_retention_all", "value": v["kpi_d1_retention_all"], "fmt": "pct", "digits": 1, "label": "D1 留存"},
        {"metric": "kpi_d30_retention_all", "value": v["kpi_d30_retention_all"], "fmt": "pct", "digits": 1, "label": "D30 留存"},
        {"metric": "kpi_funnel_start_to_deposit", "value": v["kpi_funnel_start_to_deposit"], "fmt": "pct", "digits": 1,
         "label": "7 天内首充率"},
        {"metric": "kpi_net_fee_last_week", "value": v["kpi_net_fee_last_week"], "fmt": "usd", "digits": 0,
         "label": "当周净手续费收入"},
    ]


def collect_data(v):
    """看板需要的全部数据（会以 JSON 内嵌进页面）。"""
    weekly = _table("sql_03_weekly_north_star.csv")
    weekly = weekly[weekly["is_full_week"].astype(str) == "True"]
    daily = _table("sql_05_daily_trend_window.csv")
    funnel = _table("sql_14_activation_funnel.csv")
    funnel["label"] = funnel["step_name"].map(FUNNEL_CN)
    funnel["biggest_drop"] = funnel["step_conversion"] == funnel["step_conversion"].min()
    retention = _table("sql_07_cohort_retention.csv")
    retention = retention[retention["cohort_week"] != "ALL"]
    shock = _table("market_shock_window.csv").iloc[0]

    ltv90 = _table("channel_ltv_cac_90d.csv").set_index("channel")
    ltv30 = _table("channel_ltv_cac_30d.csv").set_index("channel")
    signals = _table("channel_quality_signals.csv").set_index("channel")
    channels = [{"channel": ch, "label": cn, "cac": _clean(ltv90.at[ch, "cac_per_registered_usd"]),
                 "ltv": _clean(ltv90.at[ch, "ltv_per_registered_usd"]), "ltv_to_cac": _clean(ltv90.at[ch, "ltv_to_cac"]),
                 "ltv_to_cac_30d": _clean(ltv30.at[ch, "ltv_to_cac"]), "d30": _clean(ltv90.at[ch, "d30_retention"]),
                 "net_deposit": _clean(ltv90.at[ch, "net_deposit_per_registered_usd"]),
                 "quick_cashout": _clean(signals.at[ch, "quick_cashout_share"]),
                 "gone_after_d7": _clean(signals.at[ch, "gone_after_d7_share"])} for ch, _, cn in CHANNELS]

    monitor = _table("sql_10_daily_signup_monitor.csv").rename(columns={"signup_date": "date",
                                                                       "baseline_completion": "baseline"})
    monitor["alert"] = monitor["alert"].astype(str) == "True"
    alerts = _table("incident_alert_runs.csv")
    alerts["metric_cn"] = alerts["metric"].map(METRIC_CN)
    alerts["verdict"] = ["确认（累计 ≥ 告警日门槛）" if n >= config.INCIDENT_MIN_ALERT_DAYS else "短暂波动，未确认"
                         for n in alerts["n_alert_days"]]
    sig = _table("exp_tier_effects.csv").set_index("value_tier")["significant_holm"].astype(str) == "True"
    experiment = [{"tier": t, "label": f"{cn}层", "uplift_pp": v[f"exp_uplift_{t}"],
                   "ci_low_pp": v[f"exp_uplift_{t}_ci_low"], "ci_high_pp": v[f"exp_uplift_{t}_ci_high"],
                   "return_control": v[f"exp_return_control_{t}"], "return_treatment": v[f"exp_return_treatment_{t}"],
                   "n_treatment": v[f"exp_tier_n_treatment_{t}"], "n_control": v[f"exp_tier_n_control_{t}"],
                   "significant": bool(sig[t])} for t, cn in TIERS]
    cost = sorted([
        {"label": "中价值层：召回 1 人", "usd": v["exp_cost_per_incr_returner_mid"], "kind": "recall", "note": "只算券钱"},
        {"label": "高价值层：召回 1 人", "usd": v["exp_cost_per_incr_returner_high"], "kind": "recall", "note": "只算券钱"},
        {"label": "应用商店：拉新 1 人", "usd": v["cac_app_store"], "kind": "cac", "note": "90 天 cohort 的 CAC"},
        {"label": "社媒投放：拉新 1 人", "usd": v["cac_paid_social"], "kind": "cac", "note": "90 天 cohort 的 CAC"},
    ], key=lambda r: r["usd"])
    texts = {k: render(t, v, note=False) for k, t in TEXTS.items() if not k.startswith("footer")}
    texts["footer"] = [render(t, v, note=False) for k, t in TEXTS.items() if k.startswith("footer")]
    return {
        "kpis": kpi_cards(v), "texts": texts,
        "weekly": _records(weekly, ["week_start", "wau", "watu", "watu_to_wau", "net_fee_revenue_usd"]),
        "daily": _records(daily, ["date", "dau", "dau_7d_avg"]),
        "events": [{"kind": "shock", "short": "币价大跌周", "start": shock["start"], "end": shock["end"],
                    "week": v["market_shock_start"], "anchor": "end"},
                   {"kind": "incident", "short": "短信验证码事故", "start": v["incident_detect_start"],
                    "end": v["incident_detect_end"], "anchor": "start"}],
        "funnel": _records(funnel, ["step_no", "step_name", "label", "users", "pct_of_step1", "step_conversion",
                                    "biggest_drop"]),
        "retention": _records(retention), "channels": channels,
        "monitor": _records(monitor, ["date", "segment", "started", "completion_rate", "baseline", "alert"]),
        "alerts": _records(alerts, ["segment", "metric_cn", "start", "end", "n_alert_days", "min_z", "verdict"]),
        "min_alert_days": config.INCIDENT_MIN_ALERT_DAYS,
        "experiment": experiment, "mde_pp": v["exp_mde_pp"], "cost": cost,
    }


def build_html(values=None):
    """把模板、样式、脚本和数据拼成一个 HTML 字符串。"""
    data = collect_data(values or load_key_values())
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    payload = payload.replace("</", "<\\/")            # 防止数据里的 "</" 提前结束 <script>
    page = (HERE / "template.html").read_text(encoding="utf-8")
    for marker, content in [("/*__CSS__*/", (HERE / "dashboard.css").read_text(encoding="utf-8")),
                            ("/*__JS__*/", (HERE / "dashboard.js").read_text(encoding="utf-8")),
                            ("/*__DATA__*/", payload)]:
        page = page.replace(marker, content.rstrip("\n"))
    return page


def write_dashboard(path=DASHBOARD_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    html = build_html()
    path.write_text(html, encoding="utf-8", newline="\n")
    return path


if __name__ == "__main__":
    print(f"已生成 {write_dashboard().relative_to(config.ROOT).as_posix()}")
