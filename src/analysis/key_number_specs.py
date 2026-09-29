"""专题分析写进 key_numbers.csv 的全部关键数字，以及每个数字"住在哪张表的哪一行哪一列"。

背景：报告、看板、Excel 只从 key_numbers.csv 取数。这里集中登记每个数字的出处：
notebook 跑完、结果表存好之后，调用 rows_from_specs(NBxx_SPECS) 按定位从 CSV 里读值写入 key_numbers；
测试再按同样的定位读一遍核对——数字永远和来源表一致，也能一眼看出每个数从哪来。
"""
from src.common.key_numbers import KeySpec

T = "outputs/tables/"


def _s(metric, table, column, where=None, unit="", note=""):
    return KeySpec(metric, T + table, column, where or {}, unit, note)


# ---------------- notebook 01：流失定义、版本事故（GT2）、币价大跌周（GT6） ----------------
_TH = {"method": "threshold_rule"}
_IMP, _RS = "incident_impact.csv", "incident_response_scenarios.csv"
_R3, _RF = {"rule": "three_alert_days"}, {"rule": "fast_path"}
NB01_SPECS = [
    _s("churn_k_days", "churn_k_selection.csv", "k", _TH, "天", "流失定义：连续 k 天没有 app_open"),
    _s("churn_k_p_return_14d", "churn_k_selection.csv", "p_return_14d", _TH, "比例", "沉默满 k 天后 14 天内自然回流的比例"),
    _s("churn_k_threshold", "churn_k_selection.csv", "threshold", _TH, "比例", "业务规则：回流率低于该阈值的最小 k"),
    _s("churn_knee_k_range30", "churn_k_selection.csv", "k", {"method": "knee_k_max_30"}, "天", "拐点法（只看 k≤30）"),
    _s("churn_knee_k_range60", "churn_k_selection.csv", "k", {"method": "knee_k_max_60"}, "天", "拐点法（只看 k≤60）：拐点随范围移动"),
    _s("churn_k_experiment_rule_p_return", "churn_k_selection.csv", "p_return_14d", {"method": "experiment_entry_rule"},
       "比例", "召回实验入组规则（21 天）对应的 14 天回流率"),
    _s("incident_detect_start", "incident_detection.csv", "start", {}, "日期", "注册完成率监控首次告警日（UTC）"),
    _s("incident_detect_end", "incident_detection.csv", "end", {}, "日期", "告警段最后一天（UTC）"),
    _s("incident_alert_days", "incident_detection.csv", "n_alert_days", {}, "天", "Android/手机号格子连续告警天数"),
    _s("incident_window_days", _IMP, "value", {"metric": "window_days"}, "天", "事故窗口长度"),
    _s("incident_affected_started", _IMP, "value", {"metric": "affected_started"}, "人", "窗口内该格子开始注册的人"),
    _s("incident_users_otp_failure", _IMP, "value", {"metric": "users_with_otp_failure"}, "人", "窗口内至少失败一次验证码的人"),
    _s("incident_completion_rate_baseline", _IMP, "value", {"metric": "completion_rate_baseline"}, "比例", "注册完成率（前后各 14 天）"),
    _s("incident_completion_rate_window", _IMP, "value", {"metric": "completion_rate_window"}, "比例", "注册完成率（事故窗口）"),
    _s("incident_d1_registered_baseline", _IMP, "value", {"metric": "d1_per_registered_baseline"}, "比例", "注册成功者 D1（基线）"),
    _s("incident_d1_registered_window", _IMP, "value", {"metric": "d1_per_registered_window"}, "比例", "注册成功者 D1（事故窗口）"),
    _s("incident_d1_per_start_baseline", _IMP, "value", {"metric": "d1_per_start_baseline"}, "比例", "D1 活跃/开始注册（基线）"),
    _s("incident_d1_per_start_window", _IMP, "value", {"metric": "d1_per_start_window"}, "比例", "D1 活跃/开始注册（事故窗口）"),
    _s("incident_lost_registrations", _IMP, "value", {"metric": "lost_registrations"}, "人", "少注册的人（反事实基线）"),
    _s("incident_lost_d1_users", _IMP, "value", {"metric": "lost_d1_users"}, "人", "少了的 D1 活跃新用户（反事实基线）"),
    _s("incident_lost_d1_users_ci_low", _IMP, "value", {"metric": "lost_d1_users_ci_low"}, "人", "95% CI 下限"),
    _s("incident_lost_d1_users_ci_high", _IMP, "value", {"metric": "lost_d1_users_ci_high"}, "人", "95% CI 上限"),
    _s("incident_lost_d1_users_did", _IMP, "value", {"metric": "lost_d1_users_did"}, "人", "双重差分口径"),
    _s("incident_otp_verify_rate_baseline", "incident_funnel.csv", "rate_baseline", {"step": "otp_sent → otp_verified"},
       "比例", "请求验证码 → 验证通过（基线）"),
    _s("incident_otp_verify_rate_window", "incident_funnel.csv", "rate_window", {"step": "otp_sent → otp_verified"},
       "比例", "请求验证码 → 验证通过（事故窗口）"),
    _s("incident_sms_timeout_per_100", "incident_error_codes.csv", "per_100_started_window",
       {"error_code": "SMS_OTP_TIMEOUT"}, "次/百人", "事故窗口每 100 个开始注册者的 SMS_OTP_TIMEOUT 失败次数（基线为 0）"),
    _s("incident_overall_d1_change_pp", "incident_drill_path.csv", "change_pp", {"dimension": "all"}, "pp",
       "全体新用户 D1/开始注册 的变化（下钻起点）"),
    _s("market_shock_start", "market_shock_window.csv", "start", {}, "日期", "市场指数 7 日跌幅最大的一周的起点"),
    _s("market_shock_index_7d_change_pct", "market_shock_window.csv", "index_change_pct", {}, "%", "该周市场指数 7 日涨跌"),
    _s("market_shock_dau_change_pct", "market_shock_behavior.csv", "change_pct", {"metric": "dau"}, "%", "DAU 变化（vs 前 14 天日均）"),
    _s("market_shock_deposit_per_dau_change_pct", "market_shock_behavior.csv", "change_pct",
       {"metric": "deposit_tx_per_dau"}, "%", "人均充值笔数变化"),
    _s("market_shock_withdraw_per_dau_change_pct", "market_shock_behavior.csv", "change_pct",
       {"metric": "withdraw_tx_per_dau"}, "%", "人均提现笔数变化"),
    _s("market_shock_sig_drop_share", "shock_vs_incident_breadth.csv", "share_significant_drop",
       {"event": "market_shock_week"}, "比例", "大跌周 DAU 显著下降的分组占比"),
    _s("market_shock_segment_change_min", "shock_vs_incident_breadth.csv", "min_change", {"event": "market_shock_week"},
       "%", "分组 DAU 变化最小值"),
    _s("market_shock_segment_change_max", "shock_vs_incident_breadth.csv", "max_change", {"event": "market_shock_week"},
       "%", "分组 DAU 变化最大值"),
    _s("incident_cells_sig_drop_share", "shock_vs_incident_breadth.csv", "share_significant_drop",
       {"event": "app_release_incident"}, "比例", "版本事故：新用户 D1 显著下降的格子占比"),
    _s("market_shock_cells_sig_drop_share", "shock_vs_incident_breadth.csv", "share_significant_drop",
       {"event": "market_shock_week_cells"}, "比例", "大跌周：同一指标（新用户 D1/开始注册）同四个格子中显著下降的占比"),
    _s("incident_confirm_day_3day_rule", _RS, "confirm_day_of_incident", _R3, "天",
       "普通规则（累计 3 个告警日）在事故第几天确认"),
    _s("incident_avoidable_share_3day_rule", _RS, "avoidable_share", _R3, "比例",
       "普通规则：确认后次日回滚可避免的 D1 损失占比（按每天实际损失加总，非均匀假设）"),
    _s("incident_avoidable_d1_3day_rule", _RS, "avoidable_lost_d1_users", _R3, "人", "普通规则：可避免的 D1 活跃新用户损失"),
    _s("incident_confirm_day_fast_path", _RS, "confirm_day_of_incident", _RF, "天", "快速通道（单日 z ≤ −6）在事故第几天确认"),
    _s("incident_avoidable_share_fast_path", _RS, "avoidable_share", _RF, "比例", "快速通道：可避免的 D1 损失占比"),
    _s("incident_avoidable_d1_fast_path", _RS, "avoidable_lost_d1_users", _RF, "人", "快速通道：可避免的 D1 活跃新用户损失"),
    _s("incident_fast_path_false_alarms", _RS, "false_alarms_outside_incident", _RF, "次",
       "快速通道在事故之外的历史检查中触发次数（误报）"),
    _s("incident_checks_outside", _RS, "checks_outside_incident", _RF, "次", "事故之外的历史每日检查次数（格子 × 天）"),
    _s("gt2_detect_lag_days", "gt_eval_incident_detection.csv", "lag_days", {"item": "start_date"}, "天",
       "真值对照：检出日 − 真实发布日"),
    _s("gt6_window_start_error_days", "gt_eval_market_shock.csv", "abs_error", {"item": "start_date"}, "天",
       "真值对照：找到的大跌周起点误差"),
]

# ---------------- notebook 02：渠道质量与预算 ----------------
_L90, _Q, _B = "channel_ltv_cac_90d.csv", "channel_quality_signals.csv", "channel_budget_scenario.csv"
NB02_SPECS = [_s("channel_cohort_cutoff", _L90, "cohort_cutoff", {"channel": "kol"}, "日期",
                 "90 天窗口完整可见的最晚注册日")]
for _ch, _short in [("referral", "referral"), ("kol", "kol"), ("app_store_search", "app_store"),
                    ("airdrop_campaign", "airdrop"), ("paid_social", "paid_social")]:
    NB02_SPECS.append(_s(f"ltv90_cac_{_short}", _L90, "ltv_to_cac", {"channel": _ch}, "倍", f"{_ch}：90 天净手续费 / CAC"))
for _ch, _short in [("airdrop_campaign", "airdrop"), ("paid_social", "paid_social"), ("kol", "kol")]:
    NB02_SPECS += [
        _s(f"cac_{_short}", _L90, "cac_per_registered_usd", {"channel": _ch}, "USD/人", f"{_ch}：每个注册用户的 CAC"),
        _s(f"ltv90_{_short}", _L90, "ltv_per_registered_usd", {"channel": _ch}, "USD/人", f"{_ch}：90 天人均净手续费"),
        _s(f"d30_{_short}", _L90, "d30_retention", {"channel": _ch}, "比例", f"{_ch}：D30 留存"),
        _s(f"netdep90_{_short}", _L90, "net_deposit_per_registered_usd", {"channel": _ch}, "USD/人",
           f"{_ch}：90 天人均净充值"),
        _s(f"quick_cashout_{_short}", _Q, "quick_cashout_share", {"channel": _ch}, "比例",
           f"{_ch}：充值者中 30 天内提走 ≥80% 的比例"),
        _s(f"gone_after_d7_{_short}", _Q, "gone_after_d7_share", {"channel": _ch}, "比例",
           f"{_ch}：第 8–29 天再没打开的比例")]
NB02_SPECS += [
    _s("budget_moved_per_30d", _B, "moved_budget_per_30d_usd", {"efficiency": 0.7}, "USD/30天", "从社媒投放挪出的预算（一半）"),
    _s("budget_gain_eff100", _B, "net_fee_90d_change_per_30d_budget_usd", {"efficiency": 1.0}, "USD", "边际回报不递减时的 90 天净手续费变化"),
    _s("budget_gain_eff70", _B, "net_fee_90d_change_per_30d_budget_usd", {"efficiency": 0.7}, "USD", "边际回报打 7 折"),
    _s("budget_gain_eff50", _B, "net_fee_90d_change_per_30d_budget_usd", {"efficiency": 0.5}, "USD", "边际回报打 5 折"),
    _s("budget_break_even_efficiency", _B, "break_even_efficiency", {"efficiency": 0.7}, "比例", "低于这个边际回报折扣，挪预算不划算"),
    _s("gt3_ltv_cac_max_abs_error", "gt_eval_channel_summary.csv", "max_abs_error", {}, "倍", "真值对照：LTV90/CAC 最大绝对误差"),
    _s("gt3_rank_agreement", "gt_eval_channel_summary.csv", "rank_agreement", {}, "比例", "真值对照：渠道排名一致的比例"),
]

# ---------------- notebook 03：激活 aha ----------------
_M, _C, _E = "activation_models.csv", "activation_combos.csv", "activation_experiment_design.csv"
NB03_SPECS = [
    _s("aha_rate", _M, "aha_rate", {"model": "naive"}, "比例", "72 小时内完成 首充+生物识别+恢复备份 的比例"),
    _s("aha_d30", _M, "d30_aha", {"model": "naive"}, "比例", "aha 组 D30"),
    _s("non_aha_d30", _M, "d30_non_aha", {"model": "naive"}, "比例", "非 aha 组 D30"),
    _s("aha_naive_gap_pp", _M, "att_pp", {"model": "naive"}, "pp", "直接对比的 D30 差距"),
    _s("aha_adjusted_pre_att_pp", _M, "att_pp", {"model": "adjusted_pre"}, "pp", "控制画像变量后的 ATT"),
    _s("aha_adjusted_att_pp", _M, "att_pp", {"model": "adjusted"}, "pp", "再控制早期投入度后的 ATT（仍不是因果效应）"),
    _s("aha_adjusted_odds_ratio", _M, "odds_ratio", {"model": "adjusted"}, "倍", "控制后的几率比"),
    _s("aha_bio_backup_only_d30", _C, "retention", {"combo": "生物识别 + 恢复备份"}, "比例", "只做生物识别+恢复备份的 D30"),
    _s("aha_none_d30", _C, "retention", {"combo": "一件都没做"}, "比例", "一件都没做的 D30"),
    _s("aha_exp_n_per_arm", _E, "n_per_arm", {"uptake_lift_pp": 10.0, "assumed_causal_effect_pp": 10.0}, "人",
       "引导实验示例情景（完成率 +10pp、因果效应 10pp，三档中的中间档，不是效应预估）每组样本量"),
    _s("aha_exp_days_needed", _E, "days_needed", {"uptake_lift_pp": 10.0, "assumed_causal_effect_pp": 10.0}, "天",
       "示例情景下按当前日新增注册需要的实验天数"),
    _s("gt1_true_causal_att_pp", "gt_eval_activation.csv", "truth", {"quantity": "adjusted_att_pp"}, "pp", "真值：aha 的真实因果效应"),
    _s("gt1_adjusted_bias_pp", "gt_eval_activation.csv", "bias_pp", {"quantity": "adjusted_att_pp"}, "pp", "真值对照：回归估计的残余偏差"),
    _s("gt1_true_selection_pp", "gt_eval_activation.csv", "truth", {"quantity": "true_selection_pp"}, "pp", "真值：直接差距中的选择偏差"),
]

# ---------------- notebook 04：流失预测 ----------------
_MT, _LG, _CT = "churn_model_metrics.csv", {"model": "logistic"}, "churn_test_contamination.csv"
NB04_SPECS = [
    _s("churn_label_days", _MT, "label_days", _LG, "天", "标签窗口 = 流失定义 k"),
    _s("churn_n_test", _MT, "n_test", _LG, "人", "测试快照人数（已剔除测试期内的召回实验参与者）"),
    _s("churn_auc_logistic", _MT, "auc", _LG, "AUC", "测试快照 AUC（逻辑回归，选定模型；已剔除测试期内的召回实验参与者）"),
    _s("churn_auc_hgb", _MT, "auc", {"model": "hist_gbdt"}, "AUC", "测试快照 AUC（梯度提升树）"),
    _s("churn_prauc_logistic", _MT, "pr_auc", _LG, "PR-AUC", "测试快照 PR-AUC（逻辑回归）"),
    _s("churn_brier_logistic", _MT, "brier", _LG, "Brier", "Brier 分数（越低越好）"),
    _s("churn_brier_baseline", _MT, "brier_baseline", _LG, "Brier", "全猜基础率时的 Brier"),
    _s("churn_max_calibration_gap_pp", _MT, "max_calibration_gap_pp", _LG, "pp", "校准：10 组里最大偏差"),
    _s("churn_base_rate_train", _MT, "base_rate_train", _LG, "比例", "训练集流失率"),
    _s("churn_base_rate_test", _MT, "base_rate_test", _LG, "比例", "测试集流失率"),
    _s("churn_top_decile_lift", "churn_decile_lift.csv", "lift", {"model": "logistic", "decile": 1}, "倍", "风险最高 10% 的流失率 / 平均"),
    _s("churn_top_decile_rate", "churn_decile_lift.csv", "churn_rate", {"model": "logistic", "decile": 1}, "比例", "风险最高 10% 的实际流失率"),
    _s("churn_top3_decile_capture", "churn_decile_lift.csv", "cum_capture", {"model": "logistic", "decile": 3}, "比例",
       "风险最高 30% 覆盖的流失者比例"),
    _s("churn_rate_snapshot_0301", "churn_snapshot_base_rates.csv", "churn_rate", {"snapshot": "2026-03-01"}, "比例",
       "标签窗口含大跌周的快照流失率"),
    _s("churn_rate_snapshot_0401", "churn_snapshot_base_rates.csv", "churn_rate", {"snapshot": "2026-04-01"}, "比例",
       "最后一个训练快照的流失率"),
    _s("churn_test_exp_participants", _CT, "n_participants", {}, "人", "测试快照里的召回实验参与者（已从评估中剔除）"),
    _s("churn_test_exp_participant_share", _CT, "participant_share", {}, "比例", "参与者占测试快照的比例"),
    _s("churn_rate_exp_participants", _CT, "churn_rate_participants", {}, "比例", "参与者的流失率（部分人收到了推送 + 券）"),
    _s("churn_rate_non_participants", _CT, "churn_rate_others", {}, "比例", "非参与者的流失率"),
    _s("churn_auc_logistic_incl_participants", "churn_model_metrics_incl_participants.csv", "auc", _LG, "AUC",
       "敏感性：不剔除参与者时的测试 AUC（逻辑回归）"),
    _s("gt4_drivers_recovered", "gt_eval_churn_summary.csv", "n_recovered", {}, "个", "真值对照：方向正确且显著的 GT4 驱动数"),
    _s("gt4_drivers_total", "gt_eval_churn_summary.csv", "n_drivers", {}, "个", "真值对照：GT4 驱动总数"),
]

# ---------------- notebook 05：召回实验 ----------------
# 注意事项随数字一起走：报告用 note 写成文字，所以"点估计、CI 含 0、推算"等限定词必须写在 note 里。
# test_analysis.py 会核对 note 里写的"CI 含 0 / CI 不含 0"和来源表里的区间一致。
_EF, _EC = "exp_tier_effects.csv", "exp_economics_14d.csv"
_BUNDLE = "处理是推送 + 券的捆绑，没有只推送组，提升不能全部归给券"
_PLAN = "基于各层点估计的推算（非实测）"
_ROI_CI = {"high": "CI 含 0", "mid": "CI 含 0", "low": "CI 不含 0（略高于 0，但人均不到 1 美分）", "all": "CI 含 0"}
NB05_SPECS = [
    _s("exp_n_treatment", "exp_srm.csv", "n_treatment", {"segment": "all"}, "人", "实验组人数"),
    _s("exp_n_control", "exp_srm.csv", "n_control", {"segment": "all"}, "人", "对照组人数"),
    _s("exp_srm_p_value", "exp_srm.csv", "p_value", {"segment": "all"}, "p", "SRM 卡方检验 p 值（>0.001 不报警）"),
    _s("exp_heterogeneity_p_value", "exp_heterogeneity.csv", "p_value", {}, "p", "三层提升是否相同（Cochran Q）"),
    _s("exp_coupon_cost_total", _EC, "coupon_cost_total_usd", {"value_tier": "all"}, "USD", "券实际抵扣总额（活动成本）"),
    _s("exp_roi_all", _EC, "roi", {"value_tier": "all"}, "比例",
       f"全体：14 天增量净手续费 / 券成本。点估计；增量净手续费 95% {_ROI_CI['all']}，不能据此说券赚钱"),
    _s("exp_launch_cost_per_returner_all", "exp_launch_plan.csv", "cost_per_incremental_returner_usd",
       {"plan": "all_tiers"}, "USD/人", f"全量发券：每多召回 1 人的券成本。{_PLAN}"),
    _s("exp_launch_cost_per_returner_high_mid", "exp_launch_plan.csv", "cost_per_incremental_returner_usd",
       {"plan": "high_mid_only"}, "USD/人", f"只发高/中层：每多召回 1 人的券成本。{_PLAN}"),
    _s("exp_launch_returners_high_mid", "exp_launch_plan.csv", "expected_incremental_returners",
       {"plan": "high_mid_only"}, "人", f"只发高/中层：同等规模一波预计增量回流。{_PLAN}"),
    _s("exp_launch_cost_high_mid", "exp_launch_plan.csv", "expected_coupon_cost_usd", {"plan": "high_mid_only"}, "USD",
       f"只发高/中层：同等规模一波预计券成本。{_PLAN}"),
    _s("exp_launch_cost_all", "exp_launch_plan.csv", "expected_coupon_cost_usd", {"plan": "all_tiers"}, "USD",
       f"全量发券：同等规模一波预计券成本。{_PLAN}"),
    _s("exp_guard_net_fee_diff_all", "exp_guardrails.csv", "diff", {"value_tier": "all", "metric": "net_fee_usd"}, "USD/人",
       "护栏：人均净手续费差（实验 − 对照），点估计，CI 含 0"),
    _s("exp_guard_net_fee_p_all", "exp_guardrails.csv", "p_value", {"value_tier": "all", "metric": "net_fee_usd"}, "p",
       "护栏：人均净手续费差的 p 值"),
    _s("exp_guard_withdraw_diff_all", "exp_guardrails.csv", "diff", {"value_tier": "all", "metric": "withdraw_usd"},
       "USD/人", "护栏：人均提现差（实验 − 对照），点估计，CI 含 0"),
    _s("exp_guard_withdraw_diff_mid", "exp_guardrails.csv", "diff", {"value_tier": "mid", "metric": "withdraw_usd"},
       "USD/人", "护栏：中价值层人均提现差（显著为正，但同层人均净充值也增加）"),
    _s("exp_45d_incr_net_fee_high", "exp_economics_45d.csv", "incr_net_fee_per_treated_usd", {"value_tier": "high"},
       "USD/人", "敏感性：45 天窗口高价值层人均增量净手续费。点估计，CI 含 0"),
    _s("exp_mde_pp", "exp_power.csv", "mde_pp", {"value_tier": "high"}, "pp",
       "事前约定的最小有意义提升；披露：它等于模拟器设计的真实提升（约 +5pp），不是由成本收益推出"),
]
for _t in ("high", "mid", "low"):
    NB05_SPECS += [
        _s(f"exp_baseline_{_t}", "exp_power.csv", "baseline_return_rate", {"value_tier": _t}, "比例", f"{_t}：事前（04-30 伪实验）14 天自然回流率"),
        _s(f"exp_n_required_{_t}", "exp_power.csv", "n_required_per_arm", {"value_tier": _t}, "人",
           f"{_t}：按事前基线检测 +5pp 每组所需人数（+5pp = 模拟器设计的提升，见 exp_mde_pp）"),
        _s(f"exp_return_control_{_t}", _EF, "return_control", {"value_tier": _t}, "比例", f"{_t}：对照组 14 天回流率"),
        _s(f"exp_return_treatment_{_t}", _EF, "return_treatment", {"value_tier": _t}, "比例", f"{_t}：实验组 14 天回流率"),
        _s(f"exp_uplift_{_t}", _EF, "uplift_pp", {"value_tier": _t}, "pp", f"{_t}：14 天回流提升（{_BUNDLE}）"),
        _s(f"exp_uplift_{_t}_ci_low", _EF, "ci_low_pp", {"value_tier": _t}, "pp", f"{_t}：95% CI 下限"),
        _s(f"exp_uplift_{_t}_ci_high", _EF, "ci_high_pp", {"value_tier": _t}, "pp", f"{_t}：95% CI 上限"),
        _s(f"exp_p_holm_{_t}", _EF, "p_holm", {"value_tier": _t}, "p", f"{_t}：Holm 校正后 p 值"),
        _s(f"exp_coupon_cost_{_t}", _EC, "coupon_cost_total_usd", {"value_tier": _t}, "USD", f"{_t}：券成本"),
        _s(f"exp_cost_per_treated_{_t}", _EC, "coupon_cost_per_treated_usd", {"value_tier": _t}, "USD/人", f"{_t}：人均券成本"),
        _s(f"exp_incr_net_fee_per_treated_{_t}", _EC, "incr_net_fee_per_treated_usd", {"value_tier": _t}, "USD/人",
           f"{_t}：14 天人均增量净手续费（已扣券）。点估计；95% {_ROI_CI[_t]}"),
        _s(f"exp_roi_{_t}", _EC, "roi", {"value_tier": _t}, "比例",
           f"{_t}：14 天增量净手续费 / 券成本。点估计；增量净手续费 95% {_ROI_CI[_t]}"),
        _s(f"exp_breakeven_uplift_vs_app_store_{_t}", "exp_breakeven_uplift.csv", "breakeven_uplift_pp_vs_app_store_search",
           {"value_tier": _t}, "pp", f"{_t}：每多召回 1 人的券成本不超过应用商店 CAC 所需的最小提升（事后示意）"),
        _s(f"exp_breakeven_uplift_vs_paid_social_{_t}", "exp_breakeven_uplift.csv", "breakeven_uplift_pp_vs_paid_social",
           {"value_tier": _t}, "pp", f"{_t}：每多召回 1 人的券成本不超过社媒投放 CAC 所需的最小提升（事后示意）"),
        _s(f"gt5_true_uplift_{_t}", "gt_eval_experiment.csv", "true_uplift_pp", {"value_tier": _t}, "pp", f"真值：{_t} 真实提升"),
        _s(f"gt5_abs_error_{_t}", "gt_eval_experiment.csv", "abs_error_pp", {"value_tier": _t}, "pp", f"真值对照：{_t} 估计误差"),
    ]
_RET = "只算券钱，不含推送和运营成本；回流者的长期价值未经验证，不能和新注册用户的 CAC 直接等价"
NB05_SPECS += [
    _s("exp_uplift_all", _EF, "uplift_pp", {"value_tier": "all"}, "pp", f"全体 14 天回流提升（{_BUNDLE}）"),
    _s("exp_cost_per_incr_returner_high", _EC, "cost_per_incremental_returner_usd", {"value_tier": "high"}, "USD/人",
       f"高价值层：每多召回 1 人的券成本（介于应用商店和社媒投放 CAC 之间）。{_RET}"),
    _s("exp_cost_per_incr_returner_mid", _EC, "cost_per_incremental_returner_usd", {"value_tier": "mid"}, "USD/人",
       f"中价值层：每多召回 1 人的券成本（远低于付费渠道 CAC）。{_RET}"),
    _s("exp_incr_net_fee_high_ci_low", _EC, "incr_net_fee_ci_low", {"value_tier": "high"}, "USD/人", "高价值层增量净手续费 95% CI 下限"),
    _s("exp_incr_net_fee_high_ci_high", _EC, "incr_net_fee_ci_high", {"value_tier": "high"}, "USD/人", "高价值层增量净手续费 95% CI 上限"),
    _s("exp_holdout_waves_needed_10pct", "exp_holdout_plan.csv", "waves_needed", {"holdout_share": 0.1, "waves": 1}, "波",
       "10% 长期对照组：要测出与人均券成本相当的 45 天净手续费差，需要累计的发券波数"),
    _s("exp_holdout_waves_needed_50pct", "exp_holdout_plan.csv", "waves_needed", {"holdout_share": 0.5, "waves": 1}, "波",
       "50/50 继续实验：同上所需波数"),
]

ALL_SPECS = NB01_SPECS + NB02_SPECS + NB03_SPECS + NB04_SPECS + NB05_SPECS
