# Aurora Wallet 钱包增长专题分析报告（模拟数据）

> **数据声明**：Aurora Wallet 是虚构的钱包 App。本报告的全部数据由 `src/simulate/` **模拟生成**（{kpi_registered_users:,} 个注册用户、模拟期 2026-01-01 至 2026-06-30，参数依据见 `docs/simulation_assumptions.md`），不是任何真实公司的业务数据。模拟器里**预埋了六个带标准答案的问题**（GT1–GT6），分析过程只用业务表，标准答案只在最后的「与真值对照」一节拿来打分。
>
> **数字从哪来**：本报告由 `python run_all.py` 从模板生成，每个数字都填自 `outputs/tables/key_numbers.csv`（测试会拦下任何手打的数字）；同一个数字在 README、看板（`dashboard/index.html`）、Excel（`excel/增长模型.xlsx`）里完全一致。

配套看板（单个离线 HTML 文件，截图为浅色主题首屏）：

![看板截图](../outputs/figures/dashboard.png)

## 1. 主要结论

| 问题 | 结论 | 关键证据 | 建议 |
|---|---|---|---|
| {incident_detect_start} 起新用户 D1 为什么掉了？ | **Android v{incident_app_version} 的短信验证码故障**，只伤到「Android × 手机号注册」一个格子 | 该格子注册完成率 {incident_completion_rate_baseline:.1%} → {incident_completion_rate_window:.1%}，新错误码 {incident_error_code}；共少了约 {incident_lost_d1_users:.0f} 个 D1 活跃新用户（95% CI {incident_lost_d1_users_ci_low:.0f}–{incident_lost_d1_users_ci_high:.0f}） | 上线「系统 × 注册方式」日监控 + 单日 z ≤ −6 快速通道：可避免的损失从 {incident_avoidable_share_3day_rule:.1%} 提高到 {incident_avoidable_share_fast_path:.1%} |
| {market_shock_start} 那周 DAU 掉了三成，是产品问题吗？ | **不是**，是币价大跌的市场冲击 | DAU {market_shock_dau_change_pct:+.1f}%，{market_shock_sig_drop_share:.0%} 的分组同时显著下跌；人均提现 {market_shock_withdraw_per_dau_change_pct:+.0f}% | 指标下跌先做「普遍性检查」：普跌看外部，局部跌才下钻产品 |
| 预算该怎么分？ | 社媒投放 90 天不回本；邀请 / KOL / 应用商店约两倍回报；空投最便宜但质量最差 | LTV90/CAC：邀请 {ltv90_cac_referral:.2f}、KOL {ltv90_cac_kol:.2f}、应用商店 {ltv90_cac_app_store:.2f}、空投 {ltv90_cac_airdrop:.2f}、社媒 {ltv90_cac_paid_social:.2f} | 社媒预算分批挪走一半，每批看回报再加；空投改延迟发奖 + 反女巫 |
| 流失能提前预测吗？召回值不值？ | 能预测（AUC {churn_auc_logistic:.3f}）；推送 + 券对高、中价值层有效，对低价值层无效 | 14 天回流提升：高 {exp_uplift_high:+.1f}pp、中 {exp_uplift_mid:+.1f}pp、低 {exp_uplift_low:+.1f}pp（CI 含 0） | 只对高/中价值层上线；**不能说券赚钱**（收入端 CI 含 0），预算是否从拉新转向召回，等 holdout 读数 |
| 新用户的 aha 时刻是什么？ | 72 小时内完成「首充 + 生物识别 + 恢复备份」 | 三件都做 D30 {aha_d30:.1%} vs 其他 {non_aha_d30:.1%}；控制投入度后仍差 {aha_adjusted_att_pp:.1f}pp，但这是观察性估计，不是因果效应 | 新手引导做成三件事的清单；用鼓励式实验测真实效果 |

回到业务本身：Aurora Wallet 的增长不缺流量，缺的是把对的人留下来。具体说，监控修好之后能在事故第一天发现，预算从不回本的社媒挪到高质量渠道，召回只发给确实有效的人群，新手引导怎么改则交给实验来回答，而不是拿相关性当依据。

## 2. 专题一：留存下降排查（版本事故，GT2）

先看结果：{incident_detect_start} 起，Android 新版本 v{incident_app_version} 的短信验证码大面积超时，「Android × 手机号注册」的新用户注册完成率和 D1 同时下跌，持续 {incident_window_days} 天；iOS 同版本、Android 邮箱注册都正常。这是产品故障，不是市场或季节因素。

依据：

- 下钻路径（`incident_drill_path.csv`）：全体新用户「D1 活跃 / 开始注册」变化 {incident_overall_d1_change_pp:.1f}pp → 只在 Android 下跌 → Android 内只在手机号注册下跌：{incident_d1_per_start_baseline:.1%} → {incident_d1_per_start_window:.1%}。四个「系统 × 注册方式」格子里只有 {incident_cells_sig_drop_share:.0%} 显著下跌，问题是**局部**的。
- 漏斗定位到具体一步：「请求验证码 → 验证通过」从 {incident_otp_verify_rate_baseline:.1%} 掉到 {incident_otp_verify_rate_window:.1%}；事故窗口每百个开始注册的人出现 {incident_sms_timeout_per_100} 次 `SMS_OTP_TIMEOUT`，基线期为零。
- 影响量：注册成功者 D1（事故前基线 → 事故窗口，口径是「注册成功的人里第一天回来的比例」）从 {incident_d1_registered_baseline:.1%} 降到 {incident_d1_registered_window:.1%}；反事实基线下少了约 {incident_lost_registrations:.0f} 个注册、{incident_lost_d1_users:.0f} 个 D1 活跃新用户（95% CI {incident_lost_d1_users_ci_low:.0f}–{incident_lost_d1_users_ci_high:.0f}；双重差分口径 {incident_lost_d1_users_did:.0f}，两种口径一致）。
- 监控（`sql/10_daily_signup_monitor.sql`）：用「两到六周前」的滞后基线（不让正在发生的事故把基线拉低），{incident_detect_start} 当天就告警，连续 {incident_alert_days} 天。

![版本事故时间线](../outputs/figures/fig02_incident_timeline.png)

![事故窗口的错误码](../outputs/figures/fig03_incident_error_codes.png)

我的建议：

1. 把「每日 × 系统 × 注册方式」注册完成率监控上线为告警，规则写清：普通告警累计 3 个告警日才确认（防单日波动误报），另加「单日 z ≤ −6 立即呼叫值班」的快速通道。z ≤ −6 是按正态尾部概率事先定的阈值（单侧概率约十亿分之一），**不是对着这次事故调出来的**。
2. 短信通道、登录相关的改动一律灰度发布，先放一小部分安卓用户，看完成率再全量。

预计效果：按累计 3 个告警日规则，第 {incident_confirm_day_3day_rule} 天确认、次日回滚，可避免 {incident_avoidable_share_3day_rule:.1%} 的 D1 损失（约 {incident_avoidable_d1_3day_rule:.0f} 人）；加快速通道第 {incident_confirm_day_fast_path} 天就能确认，可避免 {incident_avoidable_share_fast_path:.1%}（约 {incident_avoidable_d1_fast_path:.0f} 人）。快速通道在事故之外的 {incident_checks_outside} 次历史检查里误报 {incident_fast_path_false_alarms} 次。

需要注意：按自然日切窗口，首尾两天混入了正常时段；假设确认后次日即回滚；快速通道的误报率只在半年历史上验证过；新用户首日体验差对 D7、D30 的长期影响没有量化。

## 3. 专题二：市场冲击还是产品问题（币价大跌周，GT6）

先看结果：{market_shock_start} 那一周 DAU 大跌、提现激增，是**市场冲击**而不是产品问题；它和上面的版本事故有完全不同的「指纹」。

依据：

- 同一周市场指数一周内跌了 {market_shock_index_7d_change_pct:.1f}%；DAU 比前 14 天日均 {market_shock_dau_change_pct:+.1f}%，人均充值笔数 {market_shock_deposit_per_dau_change_pct:+.1f}%，人均提现笔数 {market_shock_withdraw_per_dau_change_pct:+.1f}%。
- **普遍性**是关键区别：DAU 在所有分组里 {market_shock_sig_drop_share:.0%} 显著下跌（各组跌幅 {market_shock_segment_change_min:.1f}% 到 {market_shock_segment_change_max:.1f}%）。用同一个指标（新用户 D1 / 开始注册）、同四个格子比较：大跌周 {market_shock_cells_sig_drop_share:.0%} 的格子显著下跌，版本事故只有 {incident_cells_sig_drop_share:.0%}。
- 流失模型的训练快照也受影响：标签窗口包含大跌周的快照流失率 {churn_rate_snapshot_0301:.1%}，最后一个训练快照 {churn_rate_snapshot_0401:.1%}——模型要定期再校准。

![普跌 vs 局部跌](../outputs/figures/fig04_shock_vs_incident_breadth.png)

![市场指数与 DAU](../outputs/figures/fig05_market_vs_dau.png)

我的建议：指标下跌时先做「普遍性检查」——所有分组一起跌，先看外部因素（行情、节假日、竞品）；只有个别格子跌，才下钻查版本和功能。市场大跌时运营动作是推送风险提示和稳定币理财，而不是排查 bug。

预计效果：避免把市场波动当成产品事故而浪费排查资源，也避免把产品事故甩锅给市场。

需要注意：只和前 14 天比较；空投用户本来就在自然流失，基期不完全干净；模拟器没有竞品、节假日等其他外部因素，真实业务里普遍性检查要排除的东西更多。

## 4. 专题三：渠道质量与预算重分配（GT3）

先看结果：按「每花一美元买量，90 天收回多少净手续费」（LTV90/CAC）看，社媒投放是唯一不回本的渠道；邀请、KOL、应用商店回报约两倍；空投 CAC 最低，但用户质量最差。只看 30 天窗口会选错渠道。

依据：

| 渠道 | CAC（USD/注册用户） | 90 天人均净手续费 | LTV90/CAC | D30 留存 |
|---|---|---|---|---|
| 邀请 | {cac_referral:.2f} | {ltv90_referral:.2f} | **{ltv90_cac_referral:.2f}** | {d30_referral:.1%} |
| KOL | {cac_kol:.2f} | {ltv90_kol:.2f} | **{ltv90_cac_kol:.2f}** | {d30_kol:.1%} |
| 应用商店搜索 | {cac_app_store:.2f} | {ltv90_app_store:.2f} | **{ltv90_cac_app_store:.2f}** | {d30_app_store:.1%} |
| 空投活动 | {cac_airdrop:.2f} | {ltv90_airdrop:.2f} | **{ltv90_cac_airdrop:.2f}** | {d30_airdrop:.1%} |
| 社媒投放 | {cac_paid_social:.2f} | {ltv90_paid_social:.2f} | **{ltv90_cac_paid_social:.2f}** | {d30_paid_social:.1%} |

- 只含 {channel_cohort_cutoff} 及以前注册、90 天窗口看满的 cohort（右删失处理），CAC 和 LTV 用同一批人。
- 空投的羊毛痕迹：充值者里 {quick_cashout_airdrop:.1%} 充了很快又把八成以上提走（KOL 只有 {quick_cashout_kol:.1%}），{gone_after_d7_airdrop:.1%} 注册一周后再没打开（KOL {gone_after_d7_kol:.1%}）；90 天人均净充值只有 ${netdep90_airdrop:,.0f}（KOL ${netdep90_kol:,.0f}）。
- 30 天窗口下所有渠道都低于回本线、排名也不同；90 天窗口才分得出好坏。
- Excel 回本模型（`excel/增长模型.xlsx`「渠道LTV回本」页）把 90 天拆成 3 个月的「活跃率 × 每活跃用户净手续费」：邀请第 {excel_payback_month_referral} 个月、KOL 第 {excel_payback_month_kol} 个月、应用商店第 {excel_payback_month_app_store} 个月、空投第 {excel_payback_month_airdrop} 个月回本（都在实测的前 3 个月内）；社媒投放按外推要到第 {excel_payback_month_paid_social} 个月（假设第 4 个月起活跃率每月乘 {excel_decay_paid_social:.2f}），这是外推情景，不是实测。

![渠道 LTV/CAC](../outputs/figures/fig06_channel_ltv_cac.png)

我的建议：

1. 把社媒投放一半的预算（约每 30 天 ${budget_moved_per_30d:,.0f}）**分批**挪给邀请 / KOL / 应用商店，每批先看 30 天窗口的早期信号、再看 90 天回报，然后再加码。
2. 空投暂不加预算：奖励改为分期 / 延迟发放并加反女巫规则；渠道评估从「CAC 最低」改为「LTV/CAC + 质量信号」。
3. 渠道 ROI 看板同时展示 30 天窗口和 90 天窗口，预算决策以看满 90 天的 cohort 为准。

预计效果：如果挪过去的钱边际回报打七折，每 30 天多 ${budget_gain_eff70:,.0f} 的 90 天净手续费（不打折 ${budget_gain_eff100:,.0f}，打五折 ${budget_gain_eff50:,.0f}）；边际回报低于平均的 {budget_break_even_efficiency:.0%} 就不划算——这就是分批挪、边挪边看的原因。

需要注意：LTV 只含 90 天净手续费，不含其他收入，也不是完整生命周期；平均回报 ≠ 边际回报，渠道容量有限；快进快出和一次性用户只是羊毛痕迹，不等于女巫账户；第 4 个月起的回本月份依赖外推假设。

## 5. 专题四：流失预警与召回 ROI（GT4 / GT5）

### 流失定义与预警模型

先看结果：流失定义取「连续 {churn_k_days} 天没有打开 App」；用简单的逻辑回归就能提前一个周期识别高风险用户，体验问题（跨链失败、手续费冲击、没开生物识别）是可干预的流失前兆。

依据：

- 流失定义不拍脑袋：回流曲线没有明显拐点（拐点法随观察范围在 {churn_knee_k_range30}–{churn_knee_k_range60} 天之间移动），所以用业务规则——沉默 k 天后 14 天自然回流率低于 {churn_k_threshold:.0%} 的最小 k；k = {churn_k_days} 时回流率 {churn_k_p_return_14d:.1%}。召回实验入组用的 21 天规则对应回流率 {churn_k_experiment_rule_p_return:.1%}，口径一致。
- 模型按时间切分（多个较早快照训练、一个较晚快照测试，特征只用快照日之前的数据）：测试 AUC 逻辑回归 {churn_auc_logistic:.3f}、梯度提升树 {churn_auc_hgb:.3f}，PR-AUC {churn_prauc_logistic:.3f}（基础率 {churn_base_rate_test:.1%}）；Brier {churn_brier_logistic:.3f}（全猜基础率 {churn_brier_baseline:.3f}），十组校准最大偏差 {churn_max_calibration_gap_pp:.1f}pp。复杂模型没有更好，选逻辑回归（好解释、好上线）。
- 测试快照里有 {churn_test_exp_participants:,} 个召回实验参与者（占 {churn_test_exp_participant_share:.1%}，部分人收到了推送 + 券，流失率 {churn_rate_exp_participants:.1%}），已从评估中剔除；不剔除时 AUC {churn_auc_logistic_incl_participants:.3f}。
- 风险最高的十分之一用户实际流失率 {churn_top_decile_rate:.1%}（平均的 {churn_top_decile_lift:.2f} 倍）；风险最高的三成用户覆盖了 {churn_top3_decile_capture:.1%} 的流失者。

![流失定义：回流曲线](../outputs/figures/fig01_return_curve.png)

![校准与十分位提升](../outputs/figures/fig09_churn_calibration_lift.png)

![置换重要性](../outputs/figures/fig10_churn_importance.png)

### 召回实验：推送 + 跨链手续费减免券

先看结果：对已流失用户「推送 + 券」，高、中价值层的 14 天回流显著提升，低价值层没有效果（异质效应）。召回一个人的券钱比拉一个新用户便宜，但**收入端还看不出赚还是亏**。

依据：

- 实验设计：事前用伪实验基线做功效分析（事前约定的最小有意义提升 {exp_mde_pp:.0f}pp；披露：它等于模拟器设计的真实提升，不是由成本收益推出的）；随机化检查 SRM p = {exp_srm_p_value:.2f}（实验组 {exp_n_treatment:,}、对照组 {exp_n_control:,}）。
- 14 天回流提升（处理是「推送 + 券」的捆绑，没有只推送组，提升不能全部归给券）：

| 价值层（分组前累计充值） | 对照组 → 实验组回流 | 提升 | 95% CI | Holm 校正 p |
|---|---|---|---|---|
| 高（≥ $200） | {exp_return_control_high:.1%} → {exp_return_treatment_high:.1%} | **{exp_uplift_high:+.2f}pp** | {exp_uplift_high_ci_low:.2f} ~ {exp_uplift_high_ci_high:.2f} | {exp_p_holm_high:.4f} |
| 中（$20–200） | {exp_return_control_mid:.1%} → {exp_return_treatment_mid:.1%} | **{exp_uplift_mid:+.2f}pp** | {exp_uplift_mid_ci_low:.2f} ~ {exp_uplift_mid_ci_high:.2f} | {exp_p_holm_mid:.1e} |
| 低（< $20） | {exp_return_control_low:.1%} → {exp_return_treatment_low:.1%} | {exp_uplift_low:+.2f}pp | {exp_uplift_low_ci_low:.2f} ~ {exp_uplift_low_ci_high:.2f}（CI 含 0） | {exp_p_holm_low:.2f} |

- 三层提升是否相同的检验 p = {exp_heterogeneity_p_value:.1e}：异质效应是真的。
- 成本（券按实际抵扣计入，只算券钱，不含推送和运营成本）：每多召回 1 人，中价值层 ${exp_cost_per_incr_returner_mid:.2f}，**远低于**付费渠道 CAC；高价值层 ${exp_cost_per_incr_returner_high:.2f}，**介于**应用商店（${cac_app_store:.2f}）和社媒投放（${cac_paid_social:.2f}）CAC 之间。高价值层要比应用商店拉新还便宜，提升需要达到 {exp_breakeven_uplift_vs_app_store_high:.1f}pp（实测 {exp_uplift_high:.1f}pp）。
- 收入（护栏）：14 天人均增量净手续费是点估计，CI 含 0——高价值层 95% CI {exp_incr_net_fee_high_ci_low:.2f} ~ {exp_incr_net_fee_high_ci_high:.2f} USD/人；全体「增量净手续费 / 券成本」点估计 {exp_roi_all:.2f}，同样 CI 含 0；把窗口拉长到一个半月，高价值层点估计变成 {exp_45d_incr_net_fee_high:.2f} USD/人。所以**不能说券赚钱**，也不能说亏钱。
- 其他护栏：全体人均提现差 {exp_guard_withdraw_diff_all:+.2f} USD（CI 含 0）；中价值层人均提现显著增加 {exp_guard_withdraw_diff_mid:+.2f} USD，但同层净充值也增加。

![召回实验分层提升](../outputs/figures/fig11_experiment_uplift.png)

![每多召回 1 人的券成本 vs CAC](../outputs/figures/fig12_experiment_cost_per_returner.png)

我的建议：

1. 召回名单 = 流失模型风险最高的三成 ∩ 高/中价值层；低价值层不发券，另做实验测别的激励。
2. 按试点规模上线，每波保留 10% 长期对照组（holdout），并加一个「只推送」组，把券本身的贡献拆出来。
3. 拉新预算是否转向召回，以 holdout 的留存和累计收入读数为准，而不是以本次 14 天的点估计为准。
4. 体验类前兆直接改产品：跨链失败后自动提示 / 退还手续费；大额交易前提示更便宜的网络；新手引导推生物识别。

预计效果：只发高/中价值层，同等规模的一波预计增量回流约 {exp_launch_returners_high_mid:.0f} 人、券成本约 ${exp_launch_cost_high_mid:,.0f}，每多召回 1 人约 ${exp_launch_cost_per_returner_high_mid:.2f}（全量发券 ${exp_launch_cost_per_returner_all:.2f}）——这些是基于各层点估计的推算（非实测）。Excel「召回ROI计算器」页可以改人数和提升重新推算。

需要注意：效果属于「推送 + 券」组合；只观察了 14 天；回流者的长期价值未经验证，每多召回 1 人的券钱不能和新注册用户的 CAC 直接划等号；收入端方差大，按 10% 长期对照组约需累计 {exp_holdout_waves_needed_10pct} 波才读得出收入差（对半分组约 {exp_holdout_waves_needed_50pct} 波）；流失模型预测的是「会不会流失」，不是「能不能被挽回」（那需要 uplift 模型或分层实验）；模型系数是相关不等于因果，每项产品改动都要单独 A/B。

## 6. 专题五：激活关键行为（GT1）

先看结果：72 小时内完成「首充 + 开启生物识别 + 完成恢复备份」三件事的用户，长期留存明显更高，是 aha 候选；但直接差距里混了大量选择偏差，**不能当成因果效应**去算新手引导的收益。

依据：

- 人群占比：{aha_rate:.1%} 的新用户在 72 小时内做完三件事（这是占比，不是留存）。留存对比：做完三件事的人 D30 留存 {aha_d30:.1%}，其他人 D30 留存 {non_aha_d30:.1%}（「做完三件事的人占比」和「其他人的 D30 留存」数值接近只是巧合，一个是占比、一个是留存率），直接差距 {aha_naive_gap_pp:.1f}pp。只做生物识别 + 恢复备份 D30 {aha_bio_backup_only_d30:.1%}；一件都没做 {aha_none_d30:.1%}。
- 控制画像变量（渠道、地区、系统、注册方式、注册周）后差距 {aha_adjusted_pre_att_pp:.1f}pp，再控制早期投入度（72 小时内打开次数）后降到 {aha_adjusted_att_pp:.1f}pp（几率比 {aha_adjusted_odds_ratio:.2f}）——这仍是观察性估计，不是因果效应：既有看不见的混杂（会偏高），也有「坏控制」（会偏低）。

![aha 组合的 D30](../outputs/figures/fig07_aha_combos.png)

![从直接差距到调整后估计](../outputs/figures/fig08_aha_estimates.png)

我的建议：新手引导把三件事做成一个带进度条的清单，而不是只推首充；同时用**鼓励式实验**测真实效果——随机给一半新用户更强的引导，先测引导能不能拉动完成率，再用「意向处理效应 ÷ 完成率提升」还原因果效应。示例情景下每组需要 {aha_exp_n_per_arm:,} 人、约 {aha_exp_days_needed} 天。

预计效果：方向正确的引导改版 + 一个能用于预算决策的因果数字；避免用「{aha_naive_gap_pp:.0f}pp × 推动人数」高估改版收益。

需要注意：aha 组合是在同一份数据上挑出来的，有过拟合风险；实验周期长（D30 结果要再等一个月）；激励本身（例如免手续费）也可能直接影响留存，需要单独的对照组。相关不等于因果，这一节给的所有差距都只能说明「做完三件事的人留得更好」。

## 7. 与真值对照

模拟器预埋了六个问题并保存了标准答案（`data/ground_truth/`，run_all 生成，不提交）。上面所有专题的分析时没有读标准答案（测试会扫描分析代码，读了就失败），这里才拿出来给方法打分。**下表左列是真值，右列是分析的发现**，两者不要混用。

| 预埋问题 | 真值（标准答案） | 分析的发现 / 估计 | 评价 |
|---|---|---|---|
| GT2 版本事故 | 真值：事故窗口注册完成率 {gt2_true_completion_rate_window:.1%}，注册成功者 D1 {gt2_true_d1_registered_baseline:.1%} → {gt2_true_d1_registered_window:.1%} | 发现：{incident_detect_start} 告警，完成率 {incident_completion_rate_window:.1%}，D1 {incident_d1_registered_baseline:.1%} → {incident_d1_registered_window:.1%} | 检出日与真实发布日相差 {gt2_detect_lag_days} 天；根因（版本、系统、注册方式、错误码）全部定位正确 |
| GT6 币价大跌周 | 真值：大跌周起点 {market_shock_start} | 发现：起点误差 {gt6_window_start_error_days} 天，判定为市场冲击 | 正确，并能和 GT2 区分开 |
| GT3 渠道质量 | 真值：空投量大价廉质最差、KOL 量小质高（各渠道真实 LTV90/CAC 见 `gt_eval_channel.csv`） | 发现：五个付费渠道 LTV90/CAC 排名与真值 {gt3_rank_agreement:.0%} 一致 | 最大绝对误差 {gt3_ltv_cac_max_abs_error:.3f} 倍 |
| GT4 流失驱动 | 真值：{gt4_drivers_total} 个驱动（沉默、未开生物识别、跨链失败、手续费冲击、净值下降） | 发现：{gt4_drivers_recovered} 个方向正确且显著 | 全部找回；但跨链失败、手续费冲击影响面小，置换重要性排名靠后 |
| GT5 召回实验 | 真值：高 {gt5_true_uplift_high:.2f}pp、中 {gt5_true_uplift_mid:.2f}pp、低 {gt5_true_uplift_low:.0f}pp | 发现：高 {exp_uplift_high:.2f}pp、中 {exp_uplift_mid:.2f}pp、低 {exp_uplift_low:.2f}pp | 误差 {gt5_abs_error_high:.2f} / {gt5_abs_error_mid:.2f} / {gt5_abs_error_low:.2f}pp；真值都落在 95% CI 内 |
| GT1 激活 | 真值：直接差距 {gt1_true_naive_gap_pp:.1f}pp = 真实因果效应 {gt1_true_causal_att_pp:.2f}pp（真值）+ 选择偏差 {gt1_true_selection_pp:.1f}pp（真值） | 发现：观察性回归估计 {aha_adjusted_att_pp:.1f}pp（不是因果效应） | 回归仍高估了 {gt1_adjusted_bias_pp:.1f}pp——这正是「观察数据给不出可靠因果数字、需要实验」的证据 |

**怎么读这张表**：GT1 是最有价值的一行。即使控制了能想到的变量，观察性估计也比真值高出一倍多；如果没有标准答案，我们只能说「可能有偏」，有了它就能量化偏多少。这也是报告里所有「建议做实验」的依据。

## 8. 局限与下一步

- **模拟数据**：参数有行业基准依据（见 `docs/simulation_assumptions.md`），但用户行为是按模型生成的，真实数据会更脏（埋点缺失、时区、重复事件）。方法可以迁移，具体数字不能拿去对标任何真实产品。
- **因果**：只有召回实验是随机实验；渠道、激活、流失驱动的结论都是相关不等于因果，需要实验验证。
- **收入口径**：LTV 只用净手续费代理；召回的收入效应目前统计上不可分辨（CI 含 0），需要 holdout 多波累计。
- **外推**：Excel 回本模型第 4 个月起是外推假设，回本月份超过 3 个月的结论只作情景参考。
- **下一步**：① 召回加「只推送」组和 10% 长期对照组；② 新手引导鼓励式实验；③ 渠道预算分批迁移并记录边际回报；④ 监控规则上线后统计真实误报率。

## 9. 复现与文件地图

- 一键复现：`python run_all.py`（模拟 → 仓库 → SQL → 五个 notebook → 看板 → Excel → 本报告和 README），同一个随机种子结果逐字节一致。
- SQL：`sql/` 下由浅入深的查询，结果在 `outputs/tables/sql_*.csv`；口径见 `docs/metrics_dictionary.md`。
- 专题分析：`notebooks/`（由 `tools/build_notebooks/` 生成），结果表在 `outputs/tables/`，图在 `outputs/figures/`。
- 看板：`dashboard/index.html`（单文件，双击打开）；Excel：`excel/增长模型.xlsx`（交叉校验 {excel_crosscheck_n_consistent}/{excel_crosscheck_n_checks} 项与 Python 一致，其中 {excel_crosscheck_n_linked} 项对上了 notebook 的分析结果）。
