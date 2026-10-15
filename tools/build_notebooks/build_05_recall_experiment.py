"""生成 notebooks/05_recall_experiment.ipynb（未执行；执行和其余 notebook 一起由 run_all.py 完成）。"""
from common import DATA_NOTE, SETUP, code, md, write

cells = [
md("""
# 05 召回实验：给流失用户发跨链服务费减免券，值不值得全量上线？

""" + DATA_NOTE + """

**业务背景**：运营在 05-15 对"已流失"用户做了一次随机实验：实验组收到推送 + 跨链服务费减免券（14 天内第一笔成功跨链的
服务费最多减 $5），对照组什么都不收到。本 notebook 按**实验前约定的分析计划**回答：
1. 实验设计是否站得住（样本量够不够、随机化有没有问题）？
2. 推送 + 券让 14 天回流率提高了多少？不同价值层一样吗？
3. 有没有伤害其他指标（护栏）？算上券成本，赚还是亏？
4. 该不该上线？对谁上线？

**先说清楚测的是什么**：实验组同时收到推送和券，没有"只推送"组，所以下文的提升属于**推送 + 券这个组合**，
不能全部归功于券（只推送也可能召回一部分人）。§7 的建议里会补上拆分方案。
"""),
md("## 0. 准备工作"),
code(SETUP + '''

from statsmodels.stats.proportion import proportions_ztest

from src.analysis.charts_growth import TIER_CN, plot_cost_per_returner, plot_uplift
from src.analysis.experiment import (breakeven_uplift, economics_table, guardrail_table, heterogeneity_test,
                                     holdout_plan, launch_plan, power_table, pre_period_baseline, srm_table,
                                     tier_effects, user_outcomes)
from src.analysis.key_number_specs import NB05_SPECS


def usd(v, d=2, sign=False):
    """美元金额：负号写在 $ 前面（-$0.27，而不是 $-0.27）；sign=True 时正数也带 +。"""
    return f"{'-' if v < 0 else ('+' if sign else '')}${abs(v):,.{d}f}"'''),

md(f"""
## 1. 实验设计（实验开始前约定，事后不改）

| 项目 | 约定 |
|---|---|
| 人群 | 05-15 00:00 时已注册、且之前连续 21 天没有打开 App 的用户（比 notebook 01 的流失定义 k = 19 天更严） |
| 分组 | 用户级随机，50 / 50 |
| 处理 | 实验组：推送 + 跨链服务费减免券（14 天内第一笔成功跨链，服务费最多减 $5），两者绑定；对照组：无 |
| 分层 | 按分组前累计充值分价值层：high ≥ $200、mid $20–200、low < $20（`exp_assignment.value_tier`） |
| 主指标 | 14 天回流率：[分组时刻, +14 天) 内至少打开一次 App |
| 护栏指标 | 人均净手续费（不能明显下降）、人均提现金额（不能明显上升）、人均净充值 |
| 检验 | 每层两比例 z 检验，双侧 α = 0.05；3 个分层检验用 Holm 校正；窗口结束后**只看一次**（不中途偷看） |
| 最小有意义提升（MDE） | **+5pp**。这是事前和业务方约定的假设：低于 +5pp，推送打扰和券预算不值得；它也决定了需要多少样本 |

**披露**：+5pp 恰好等于模拟器设定的效果量（见 `docs/simulation_assumptions.md`），并不是从业务规则独立推出来的。
更站得住的定法是成本规则："每多召回 1 人的券成本不超过拉新 CAC"，倒推需要的最小提升——§6.1 用本次数据把这个规则算了一遍，
下次实验应在事前按它定 MDE。
"""),

md("""
## 2. 事前功效分析：样本量够吗？

要算样本量，得先知道"不发券时自然回流率"大概多少。不能用实验对照组（那是看结果之后的数据），
所以用**实验前**的历史数据做一次"伪实验"：在 04-30 用完全相同的入组和分层规则圈人，看他们之后 14 天的自然回流率（04-30 + 14 天 < 05-15，窗口在实验开始前结束）。
"""),
code('''baseline = save_table(pre_period_baseline(con, C.EXP_PRE_PERIOD_DATE), "exp_pre_period_baseline.csv")
outcomes = user_outcomes(con, C.RETURN_WINDOW_DAYS)
power = save_table(power_table(baseline, outcomes), "exp_power.csv")
power'''),
code('''pw = power.set_index("value_tier")
display(Markdown(
    "**怎么读**：自然回流率越高，检测同样 +5pp 需要的人越多（方差更大）。三层实际每组人数都超过了所需人数"
    f"（high 需要 {pw.at['high', 'n_required_per_arm']:,}、实际约 {min(pw.at['high', 'n_control'], pw.at['high', 'n_treatment']):,}），"
    f"按实际人数，最小可检测提升 high {pw.at['high', 'achievable_mde_pp']:.1f}pp、mid {pw.at['mid', 'achievable_mde_pp']:.1f}pp、"
    f"low {pw.at['low', 'achievable_mde_pp']:.1f}pp——功效足够。" if pw["enough_power"].all() else
    "**注意**：有分层样本量不足，结论需谨慎。"))'''),

md("## 3. 随机化检查（SRM）：先确认两组人数比例正常，再看结果\n\n如果两组人数明显偏离 50/50（样本比例失衡，Sample Ratio Mismatch），说明分组或埋点有 bug，结果不可信。用卡方检验，p < 0.001 报警。"),
code('''srm = save_table(srm_table(outcomes), "exp_srm.csv")
assert not srm["srm_flag"].any(), "SRM 报警：先排查分组/埋点，不要看结果"
srm'''),

md("## 4. 主指标：14 天回流率\n\n每层分别做两比例 z 检验：z 用合并比例的标准误（原假设下两组相同），95% CI 用不合并的标准误。"),
code('''effects = save_table(tier_effects(outcomes), "exp_tier_effects.csv")
effects[["value_tier", "n_treatment", "n_control", "return_treatment", "return_control", "uplift_pp",
         "ci_low_pp", "ci_high_pp", "p_value", "p_holm", "significant_holm"]]'''),
md("**对账**：手写的 z 检验和 statsmodels 的 `proportions_ztest` 结果应该一致（单元测试里也用已知数值核对过）。"),
code('''check = []
for t in ["high", "mid", "low", "all"]:
    g = outcomes if t == "all" else outcomes[outcomes["value_tier"] == t]
    x = g.groupby("exp_group")["returned"].agg(["sum", "size"]).loc[["treatment", "control"]]
    z_sm, p_sm = proportions_ztest(x["sum"].to_numpy(), x["size"].to_numpy())
    row = effects.set_index("value_tier").loc[t]
    check.append({"value_tier": t, "ours_z": row["z"], "statsmodels_z": z_sm,
                  "ours_p_value": row["p_value"], "statsmodels_p_value": p_sm})
check = save_table(pd.DataFrame(check), "exp_ztest_crosscheck.csv")   # p 值保留 4 位有效数字，极小的 p 不会被写成 0
assert (check["ours_z"] - check["statsmodels_z"]).abs().max() < 1e-3
check'''),
code('''het = heterogeneity_test(effects)
het = save_table(pd.DataFrame([het]), "exp_heterogeneity.csv")
ef = effects.set_index("value_tier")
fig = plot_uplift(
    effects, 100 * C.EXP_MDE,
    title=(f"推送 + 券对高、中价值层有效（+{ef.at['high', 'uplift_pp']:.1f}pp、+{ef.at['mid', 'uplift_pp']:.1f}pp），"
           f"对低价值层几乎没用（{ef.at['low', 'uplift_pp']:+.1f}pp）"),
    subtitle=(f"14 天回流率 实验组减对照组，95% CI；三层效果是否相同的检验 p = {het.at[0, 'p_value']:.1g}"
              f"（Cochran's Q）→ 不能只看全体平均 {ef.at['all', 'uplift_pp']:+.1f}pp"))
show(fig, "fig11_experiment_uplift.png")
het'''),
md("""
**怎么读**：
- 高、中价值层的提升显著（Holm 校正后仍显著），点估计都超过事前约定的 +5pp；低价值层的 CI 跨过 0。
- 三层效果明显不同（异质性检验 p 很小）。全体平均提升被低价值层（人数最多）稀释，**只看全体会低估干预对目标人群的效果，
  也会把钱浪费在没反应的人身上**。
- 为什么低价值层没反应？一个可能的解释：券减免的是**跨链服务费**，累计充值不到 $20 的用户本来就很少跨链，券对他们没有吸引力；
  而推送单独的作用在这个设计里测不出来（没有只推送组）。
- 分层是实验前就定好的（不是看完数据再切），并做了多重检验校正，所以这里的异质性结论是可信的。
"""),

md("""
## 5. 护栏指标：有没有伤害别的东西？

数据里**没有**退订推送、投诉、卸载之类的事件，所以"打扰用户"的代价测不了（局限）。能测的护栏是金额类：
券会不会让用户"薅完就走"（提现增加）、会不会因为减免让净收入下降？用 Welch t 检验比较人均值。
"""),
code('''guard = save_table(guardrail_table(outcomes), "exp_guardrails.csv")
guard'''),
code('''gi = guard.set_index(["value_tier", "metric"])
flags = guard[guard["p_value"] < 0.05]
display(Markdown(
    f"**全体**：人均净手续费差 {usd(gi.at[('all', 'net_fee_usd'), 'diff'], 3, sign=True)}（p = {gi.at[('all', 'net_fee_usd'), 'p_value']:.2f}），"
    f"人均提现差 {usd(gi.at[('all', 'withdraw_usd'), 'diff'], 1, sign=True)}（p = {gi.at[('all', 'withdraw_usd'), 'p_value']:.2f}）——没有发现明显伤害。\\n\\n"
    f"**分层**：{len(guard)} 个护栏检验里有 {len(flags)} 个 p < 0.05。值得注意的是中价值层人均提现增加 "
    f"{usd(gi.at[('mid', 'withdraw_usd'), 'diff'], 2, sign=True)}（p = {gi.at[('mid', 'withdraw_usd'), 'p_value']:.3f}），"
    f"但同层人均净充值也增加 {usd(gi.at[('mid', 'net_deposit_usd'), 'diff'], 1, sign=True)}——回来的人有充有提、净流入为正，"
    "不是「拿了券就把钱提走」。其余显著项都是正向（充值、手续费增加），金额很小。\\n\\n"
    f"**提醒**：做了 {len(guard)} 个检验，按 5% 的水平本来就可能偶然冒出个别显著；金额指标方差很大（少数大户决定均值），"
    "CI 很宽——这说明**没测出伤害**，不等于**证明没有伤害**。"))'''),

md("""
## 6. 经济账：算上券成本，赚还是亏？

券是服务费减免：平台少收的钱 = 券成本（`coupon_discount_usd`）。所有指标都以"每个实验组用户"为单位：
- **增量净手续费** = 实验组人均（服务费 − 券抵扣）− 对照组人均服务费 → 已经扣掉券成本；
- **ROI** = 增量净手续费总额 ÷ 券成本总额；
- **每多召回 1 人的券成本** = 券成本总额 ÷（提升 × 实验组人数）。
"""),
code('''econ = save_table(economics_table(outcomes, effects), "exp_economics_14d.csv")
econ'''),
md("14 天窗口很短，回流用户之后可能还会继续交易。用 45 天窗口（05-15 ~ 06-28，数据截止前结束）做敏感性检查："),
code('''out45 = user_outcomes(con, 45)
econ45 = save_table(economics_table(out45, tier_effects(out45)), "exp_economics_45d.csv")
econ45[["value_tier", "coupon_cost_total_usd", "incr_net_fee_per_treated_usd", "incr_net_fee_ci_low",
        "incr_net_fee_ci_high", "roi"]]'''),
code('''ec, e45 = econ.set_index("value_tier"), econ45.set_index("value_tier")
ltv = pd.read_csv(C.TABLES_DIR / "channel_ltv_cac_90d.csv").set_index("channel")
refs = {"社媒投放 CAC": ltv.at["paid_social", "cac_per_registered_usd"],
        "应用商店 CAC": ltv.at["app_store_search", "cac_per_registered_usd"]}
fig = plot_cost_per_returner(
    econ,
    refs,
    title=(f"中价值层多召回 1 人花 ${ec.at['mid', 'cost_per_incremental_returner_usd']:.2f}，远低于拉新 CAC；"
           f"高价值层 ${ec.at['high', 'cost_per_incremental_returner_usd']:.2f}，介于两个渠道的 CAC 之间"),
    subtitle=("券成本 ÷ 增量回流人数（只画提升显著的层）；虚线 = notebook 02 的渠道 CAC（每个新注册用户）。\\n"
              "14 天回流者不等于新注册用户，回流者的长期价值还没被验证，两者不能直接等价"))
show(fig, "fig12_experiment_cost_per_returner.png")'''),
code('''display(Markdown(
    f"**怎么读**：券成本很低（全实验 ${ec.at['all', 'coupon_cost_total_usd']:,.0f}，人均 ${ec.at['all', 'coupon_cost_per_treated_usd']:.3f}），"
    "因为只有回流后真的用券跨链才产生成本，而且小额跨链只抵 $1 左右。"
    f"14 天增量净手续费金额很小：全体人均 {usd(ec.at['all', 'incr_net_fee_per_treated_usd'], 3, sign=True)}"
    f"（CI {usd(ec.at['all', 'incr_net_fee_ci_low'], 3)} ~ {usd(ec.at['all', 'incr_net_fee_ci_high'], 3)}，含 0）；"
    f"券成本主要花在高价值层，它的 CI 也含 0（{usd(ec.at['high', 'incr_net_fee_ci_low'], 2)} ~ {usd(ec.at['high', 'incr_net_fee_ci_high'], 2)}/人）。"
    f"45 天窗口下全体和高价值层的点估计翻负（ROI {e45.at['all', 'roi']:.2f}、{e45.at['high', 'roi']:.2f}）——**收入端统计上看不出赚还是亏**。"
    "（低价值层 14 天的增量净手续费 CI 略高于 0，但人均不到 1 美分，没有业务意义。）"
    "所以上线的理由只能是「主指标显著：用可控的券成本换回一批活跃用户」，而不是「券本身能赚钱」；"
    "这些回流者值不值这个价，要靠 §7 的长期对照组来回答。"))'''),

md("""
### 6.1 用成本规则倒推"最小值得做的提升"

每多召回 1 人的券成本 = 人均券成本 ÷ 提升。要它不超过某个渠道的 CAC，提升至少要 **人均券成本 ÷ CAC**。
这里用本次实验的人均券成本近似（事后示意；真实工作中应在实验前用历史用券率估计）：
"""),
code('''cac_refs = {"app_store_search": ltv.at["app_store_search", "cac_per_registered_usd"],
            "paid_social": ltv.at["paid_social", "cac_per_registered_usd"]}
be = save_table(breakeven_uplift(econ, cac_refs), "exp_breakeven_uplift.csv")
bi = be.set_index("value_tier")
display(Markdown(
    f"**怎么读**：高价值层的提升要达到 {bi.at['high', 'breakeven_uplift_pp_vs_app_store_search']:.1f}pp 才比应用商店拉新便宜、"
    f"{bi.at['high', 'breakeven_uplift_pp_vs_paid_social']:.1f}pp 才比社媒投放便宜；实测 +{ef.at['high', 'uplift_pp']:.1f}pp 落在两者之间。"
    f"中价值层只要 {bi.at['mid', 'breakeven_uplift_pp_vs_paid_social']:.1f}pp（对社媒投放）/ "
    f"{bi.at['mid', 'breakeven_uplift_pp_vs_app_store_search']:.1f}pp（对应用商店），实测 +{ef.at['mid', 'uplift_pp']:.1f}pp 远超过。"
    f"按这个规则，高价值层的 MDE 应定在约 {bi.at['high', 'breakeven_uplift_pp_vs_paid_social']:.0f}pp（对社媒投放）到"
    f"约 {bi.at['high', 'breakeven_uplift_pp_vs_app_store_search']:.0f}pp（对应用商店）之间，取决于拿哪个渠道当替代方案。"))
be'''),

md("## 7. 上线方案：全量发 vs 只发高/中价值层\n\n按实验估计的每层提升和人均券成本，推算对同等规模（本次入组人数）的流失用户发券："),
code('''plan = save_table(launch_plan(outcomes, effects, econ), "exp_launch_plan.csv")
plan'''),
code('''pl = plan.set_index("plan")
display(Markdown(
    f"**建议**：只对高、中价值层发券。和全量发相比，券成本从 ${pl.at['all_tiers', 'expected_coupon_cost_usd']:,.0f} 降到 "
    f"${pl.at['high_mid_only', 'expected_coupon_cost_usd']:,.0f}，增量回流从 {pl.at['all_tiers', 'expected_incremental_returners']:.0f} 人变为 "
    f"{pl.at['high_mid_only', 'expected_incremental_returners']:.0f} 人（低价值层本来就几乎不贡献增量），"
    f"每多召回 1 人的成本从 ${pl.at['all_tiers', 'cost_per_incremental_returner_usd']:.2f} 降到 "
    f"${pl.at['high_mid_only', 'cost_per_incremental_returner_usd']:.2f}；推送人数少 "
    f"{1 - pl.at['high_mid_only', 'users_targeted'] / pl.at['all_tiers', 'users_targeted']:.0%}，少打扰大量不会因券回来的低价值用户。"
    "以上都是用各层点估计推算的，不是实测。\\n\\n"
    "**下一波加一个「只推送」组**：推送和券是绑定测的，加一组只推送、不发券，就能拆出券本身的贡献——"
    "如果只推送就能召回大部分人，券钱可以省掉或只留给高价值层。"))'''),

md("""
### 7.1 长期对照组（holdout）：预算要不要从拉新转向召回，看它的读数

回流者的长期价值还没被证明（§6：45 天收入 CI 含 0），所以"召回比拉新划算"目前只是假设。方案：上线后每一波都随机留一部分人
**不推送、不发券**，累计几波后比较两组的 30/60 天留存和人均净手续费。先算一下要多少波才能在收入上读出结果：
"""),
code('''hold = save_table(holdout_plan(out45, int(pl.at["high_mid_only", "users_targeted"])), "exp_holdout_plan.csv")
hp = hold.set_index(["holdout_share", "waves"])
h10, h50 = hp.loc[(0.1, 1)], hp.loc[(0.5, 1)]
display(Markdown(
    f"**怎么读**：45 天人均净手续费的标准差 ${h10['metric_sd_usd']:.2f}，而人均券成本只有 ${h10['coupon_cost_per_treated_usd']:.3f}。"
    f"一波留 10% holdout，能测出的最小差异是 ${h10['mde_usd_per_user']:.2f}/人（人均券成本的 {h10['mde_to_coupon_cost']:.0f} 倍）；"
    f"要累计约 {int(h10['waves_needed'])} 波才能判断「券钱有没有从手续费里赚回来」，50/50 分也要 {int(h50['waves_needed'])} 波。\\n\\n"
    "**建议**：(1) 召回先按试点规模上线，每波固定留 10% holdout；(2) 先看 holdout 的 30/60 天留存差（0/1 指标，波动比金额小得多，读得更快），"
    "收入差累计到足够波数再下结论；(3) **只有 holdout 读数显示回流者能留下来、并带来收入之后，才把拉新预算挪给召回**。"))
hold'''),
md("""
**注意事项**：
- **多重检验**：分了 3 层就做了 3 次检验，偶然显著的概率变大 → 已用 Holm 校正；如果事后再按渠道、地区切更多层，只能当作探索性假设，要用新实验验证。
- **不要中途偷看**：每天看一次 p 值、一显著就停，会大幅提高假阳性率。本次在 14 天窗口结束后只分析一次；如果业务需要中途监控，要事先用序贯检验（alpha 消耗函数）。
- **新奇效应 / 长期效果**：14 天回流不代表留下来；见 §7.1 的长期对照组方案。
- **推送 + 券是捆绑处理**：效果属于组合，不能全部归给券；下一波加只推送组拆分。
- **护栏缺口**：没有退订/投诉数据，推送打扰的代价没算进来；上线前应补埋点。
- **低价值层**：不是"永远不管"，而是推送 + 这张券的组合对他们没用——可以另做实验测别的激励（例如新手任务奖励）。
"""),

md("""
## 8. 与真值对照（只有模拟数据才能做）

**以下是评估环节**：上面的分析全程只用业务表。这里才第一次读取模拟器的标准答案（`gt.experiment_truth`）：
模拟器从分组时刻的状态出发，"全员发券"和"全员不发"各跑一遍，逐人相减得到每层的真实提升。真实工作中没有这一步。
"""),
code('''from src.analysis import gt_eval

gt_exp = save_table(gt_eval.experiment_compare(con, effects), "gt_eval_experiment.csv")
gt_exp'''),
code('''display(Markdown(f"**评估**：三层的真实提升{'全部' if gt_exp['true_in_ci'].all() else '并非全部'}落在 95% CI 里，"
                 f"最大误差 {gt_exp['abs_error_pp'].max():.2f}pp。低价值层真实提升为 0，我们的结论「推送 + 券对低价值层没用」是对的。"))'''),
code('''upsert_key_numbers(rows_from_specs(NB05_SPECS))
print(f"已写入 {len(NB05_SPECS)} 个关键数字 → {C.KEY_NUMBERS_PATH.relative_to(C.ROOT)}")'''),

md("## 9. 所以呢\n\n结论只依据 §1–§7 的业务数据分析；§8 的真值对照只用来评估方法本身。"),
code('''sr = srm.set_index("segment")
rows = [
    ("推送 + 券对高、中价值流失用户有效，对低价值用户无效",
     f"14 天回流提升：high +{ef.at['high', 'uplift_pp']:.2f}pp（CI {ef.at['high', 'ci_low_pp']:.2f}~{ef.at['high', 'ci_high_pp']:.2f}），"
     f"mid +{ef.at['mid', 'uplift_pp']:.2f}pp（CI {ef.at['mid', 'ci_low_pp']:.2f}~{ef.at['mid', 'ci_high_pp']:.2f}），"
     f"low {ef.at['low', 'uplift_pp']:+.2f}pp（CI 含 0）；Holm 校正后高/中显著；SRM p = {sr.at['all', 'p_value']:.2f}",
     "只对高、中价值层上线；下一波加「只推送」组拆出券的贡献；低价值层另做实验测其他激励",
     f"同等规模一波：增量回流约 {pl.at['high_mid_only', 'expected_incremental_returners']:.0f} 人，"
     f"券成本约 ${pl.at['high_mid_only', 'expected_coupon_cost_usd']:,.0f}（全量发 ${pl.at['all_tiers', 'expected_coupon_cost_usd']:,.0f}）",
     "效果属于推送 + 券的组合（没有只推送组）；只观察 14 天；增量和成本是按点估计推算；分层只按充值金额"),
    ("中价值层召回成本远低于 CAC；高价值层介于应用商店和社媒投放 CAC 之间；回流者长期价值未证实",
     f"每多召回 1 人的券成本：mid ${ec.at['mid', 'cost_per_incremental_returner_usd']:.2f}、high ${ec.at['high', 'cost_per_incremental_returner_usd']:.2f}；"
     f"每个新注册用户 CAC：应用商店 ${refs['应用商店 CAC']:.2f}、社媒投放 ${refs['社媒投放 CAC']:.2f}；"
     f"高价值层要比应用商店便宜需提升 {bi.at['high', 'breakeven_uplift_pp_vs_app_store_search']:.1f}pp（实测 {ef.at['high', 'uplift_pp']:.1f}pp）",
     "召回按试点规模上线并每波留 10% holdout；拉新预算是否转向召回，以 holdout 的 30/60 天留存和累计收入读数为准",
     "读数达标后，同样的钱可能换回更多活跃用户；读数不达标则避免把预算挪到留不住的人身上",
     f"只算了券钱，没算推送和运营人力；14 天回流者不等于新注册用户；收入读数按 10% holdout 需约 {int(h10['waves_needed'])} 波"),
    ("收入端看不出赚还是亏",
     f"14 天人均增量净手续费：全体 CI 含 0，高价值层 CI 含 0（{usd(ec.at['high', 'incr_net_fee_ci_low'], 2)}~{usd(ec.at['high', 'incr_net_fee_ci_high'], 2)}）；"
     f"45 天高价值层点估计 {usd(econ45.set_index('value_tier').at['high', 'incr_net_fee_per_treated_usd'], 2, sign=True)}/人；全体护栏无显著伤害（中价值层提现增加但净充值也增加）",
     "汇报时不要说「券能赚钱」；上线理由是主指标显著，收入靠 holdout 累计多波继续跟踪",
     "避免夸大收益、预算决策基于可靠指标",
     "金额指标方差大，需要更大样本；退订/投诉没有埋点，打扰成本未计入"),
]
display(Markdown(so_what_table(rows, "so_what_05_recall_experiment.csv")))'''),
]
write(cells, "05_recall_experiment.ipynb")
