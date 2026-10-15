"""生成 notebooks/03_activation.ipynb（未执行；执行和其余 notebook 一起由 run_all.py 完成）。"""
from common import DATA_NOTE, SETUP, code, md, write

cells = [
md("""
# 03 激活：新用户 72 小时内做完哪些事，更可能留下来？这是因果吗？

""" + DATA_NOTE + """

**业务背景**：产品经理发现"注册后很快完成首充、开启生物识别、做好恢复备份的人留存特别高"，
想把新手引导改成"强推这三件事"。本 notebook 回答：
1. 哪种行为组合和 D30 留存关系最强？（找 aha moment）
2. 这个差距有多少是"做了这些事带来的"（因果），多少是"本来就更投入的人才会做"（选择偏差）？
3. 怎么用实验验证？要多大样本？
"""),
md("## 0. 准备工作"),
code(SETUP + '''

from src.analysis.activation import activation_dataset, aha_estimates, combo_table, encouragement_design
from src.analysis.charts_growth import plot_aha_combos, plot_aha_estimates
from src.analysis.key_number_specs import NB03_SPECS'''),

md(f"""
## 1. 口径

- **人群**：完成注册（`is_registered`）的用户，D0 = 完成注册日；只纳入第 34 天已能观察到的人（右删失）。
- **三件事**（都要在完成注册后 72 小时内）：首次充值成功（`transactions`）、开启生物识别（`biometric_enabled`）、完成恢复备份（`backup_completed`）。
- **aha** = 三件都做了。
- **结果指标**：D30 = 完成注册后第 30 天当天打开 App；稳健性检查用 W4 = 第 28–34 天任意一天打开。
"""),
code('''df = activation_dataset(con)
print(f"纳入 {len(df):,} 个注册用户（完成注册日 {df['d0'].min():%Y-%m-%d} ~ {df['d0'].max():%Y-%m-%d}）；"
      f"整体 D30 = {df['d30'].mean():.1%}，aha 比例 = {df['aha'].mean():.1%}")'''),

md("## 2. 分组对比：8 种组合的 D30\n\n每个人按「三件事各做没做」落进 8 个组合之一（互斥），看各组的 D30 和 95% 置信区间。"),
code('''combos = save_table(combo_table(df), "activation_combos.csv")
combos[["combo", "n_users", "share_of_users", "retention", "ci_low", "ci_high"]]'''),
code('''cb = combos.set_index("combo")
top = combos.iloc[0]
fig = plot_aha_combos(
    combos,
    title=f"72 小时内三件事都做完的人 D30 = {top['retention']:.0%}，一件没做的只有 {cb.at['一件都没做', 'retention']:.0%}",
    subtitle=f"{len(df):,} 个注册用户按「72 小时内做了哪几件」分成 8 组；D30 = 完成注册后第 30 天打开 App")
show(fig, "fig07_aha_combos.png")'''),
code('''w4 = save_table(combo_table(df, outcome="w4"), "activation_combos_w4.csv")
pd.DataFrame({"D30": cb["retention"], "W4（第 28–34 天任一天）": w4.set_index("combo")["retention"]}).round(3)'''),
md("""
**观察**：
- 三件都做的组合远高于其他组合；换成 W4 口径，三件都做仍然最高、前六名顺序不变，结论不是 D30 单日口径的偶然。
- **只做首充**的人和一件没做的几乎一样——单独一个动作不够，"完整的安全设置 + 真金白银投入"才对应高留存。
- 但这只是**相关**。下一节检查：做完三件事的人，是不是本来就不一样？
"""),

md("""
## 3. 为什么不能直接说"让用户做完就能提升留存"

**选择偏差**：愿意在 72 小时内把三件事都做完的人，往往本来就更认真、更有使用需求。这些人**即使没人提醒他们做**，
也更可能留下来。直接对比把"人本来的差异"也算成了"行为的效果"。

**证据**：两组在**做这些事之前/同时**就已经很不一样——aha 组 72 小时内打开 App 的次数大约是另一组的两倍，
渠道、地区构成也不同：
"""),
code('''profile = save_table(
    df.groupby("aha").agg(n_users=("user_id", "size"), sessions_72h_mean=("sessions_72h", "mean"),
                          sessions_72h_median=("sessions_72h", "median"),
                          share_kol=("channel", lambda s: (s == "kol").mean()),
                          share_airdrop=("channel", lambda s: (s == "airdrop_campaign").mean()),
                          share_t1=("country_tier", lambda s: (s == "T1").mean())).reset_index(),
    "activation_group_profile.csv")
profile'''),

md("""
## 4. 控制看得见的差异：逻辑回归

用 statsmodels 逻辑回归，逐步加入控制变量，看 aha 的"效果"缩小多少：

| 模型 | 控制变量 | 含义 |
|---|---|---|
| naive | 无 | = 直接对比 |
| adjusted_pre | 渠道、地区、系统、注册方式、注册周 | 只控制注册时就确定的画像 |
| adjusted | 再加 log(1 + 72 小时内打开次数) | 早期投入度的代理变量 |

逻辑回归系数是"几率比"，不直观。用 **g-computation** 换算成百分点：对 aha 组的每个人，用模型分别预测"做了 aha"和
"没做 aha"的 D30，平均差值就是 **ATT（aha 组因为做了 aha 多出来的 D30，pp）**。
"""),
code('''est = save_table(aha_estimates(df), "activation_models.csv")
est[["model", "description", "odds_ratio", "or_ci_low", "or_ci_high", "p_value", "att_pp"]]'''),
code('''e = est.set_index("model")
fig = plot_aha_estimates(
    est,
    title=f"控制早期投入度后，aha 的「效果」从 {e.at['naive', 'att_pp']:.0f}pp 缩到 {e.at['adjusted', 'att_pp']:.0f}pp，但回归仍给不出因果数字",
    subtitle="aha 组 D30 比「假如他们没做完」高多少（逻辑回归 + g-computation，ATT）；控制得越多差距越小")
show(fig, "fig08_aha_estimates.png")'''),
md("""
**怎么读**：
- 只控制画像变量几乎没变化（渠道、地区等不是主要混杂）；加入早期投入度后，差距明显缩小——直接差距里**至少有一部分是选择偏差**，到底多大，回归回答不了。
- **为什么回归结果仍不能当因果效应**：
  1. **看不见的混杂**：动机、资金量、对加密资产的熟悉程度都没有数据，控制不了 → 估计偏高；
  2. **"坏控制"风险**：72 小时内打开次数和 aha 是同一时间窗口测的，做备份本身也会多打开几次 App，
     控制它会把一部分真实效果也"控制掉" → 估计偏低。两种偏差方向相反，回归给不出可靠的因果数字。
- 所以下一步不是"再加变量"，而是**做实验**。
"""),

md("""
## 5. 用实验验证：鼓励式设计（encouragement design）

不能强迫用户做完三件事，只能**鼓励**：随机把一半新用户分到实验组，给"新手清单 + 完成后首充免手续费"之类的引导。
- 实验组的 aha 完成率只会提高一部分（uptake lift，比如 +10pp）；
- 整体能观察到的 D30 差异（ITT）≈ uptake lift × aha 的真实因果效应——**两个小数相乘，效应很小，需要很大样本**。
- 用 Wald 估计 = ITT ÷ uptake lift，可以还原"做完 aha 的人"的因果效应（工具变量思路）。

下面按当前每天新增注册数，算不同假设下要跑多久（α = 0.05 双侧，功效 80%）：
"""),
code('''recent = con.execute("""
    SELECT COUNT(*) / 28.0 FROM users
    WHERE is_registered AND CAST(register_complete_ts AS DATE) > CAST($d AS DATE) - 28
""", {"d": str(last_day(con).date())}).fetchone()[0]
base = df["d30"].mean()
design = save_table(encouragement_design(base, recent), "activation_experiment_design.csv")
print(f"基线 D30 = {base:.1%}；最近 28 天平均每天新增注册 {recent:.0f} 人（两组合计）")
design'''),
code('''d = design.set_index(["uptake_lift_pp", "assumed_causal_effect_pp"])
r10, r20 = d.loc[(10.0, 10.0)].astype(int), d.loc[(20.0, 10.0)].astype(int)   # 人数和天数都是整数
r5 = d.loc[(10.0, 5.0)].astype(int)
display(Markdown(
    "**为什么以「10pp」做示例**：真实因果效应不知道，只知道它低于回归估计（约 21pp，§4）。5 / 10 / 20pp 三档覆盖"
    "「保守 / 中间 / 乐观」，正文用中间档举例。**需要披露**：模拟器的文档里写着真实因果效应约 9pp，"
    "中间档和它接近，所以不能把 10pp 当成独立的效应预估；做规划要看整张表，尤其是保守档——"
    f"如果真实效应只有 5pp、完成率只提高 10pp，每组要 {r5['n_per_arm']:,} 人、约 {r5['days_needed']} 天，实验基本做不成。\\n\\n"
    f"**结论**：如果引导能把 aha 完成率提高 10pp、aha 的真实效果是 10pp，ITT 只有 {d.at[(10.0, 10.0), 'itt_pp']:.1f}pp，"
    f"每组要 {r10['n_per_arm']:,} 人、约 {r10['days_needed']} 天。把引导做得更有效（完成率 +20pp）能缩到 "
    f"{r20['days_needed']} 天——**提高 uptake 比延长实验更有效**。实际做法：先用 1–2 周做小流量 A/A + 引导文案测试，"
    "确认 uptake 能拉动，再上正式实验；同时拆开测单个动作（例如只推恢复备份），它们的 uptake 更容易拉动。"))'''),

md("""
## 6. 与真值对照（只有模拟数据才能做）

**以下是评估环节**：上面的分析全程只用业务表。这里才第一次读取模拟器的标准答案（`gt.aha_effect`）：模拟器知道每个人
"做不做 aha"时的 D30，所以知道真实因果效应和选择偏差各是多少。真实工作中没有这一步——这也正是需要做实验的原因。
"""),
code('''from src.analysis import gt_eval

gt_aha = save_table(gt_eval.aha_compare(con, est), "gt_eval_activation.csv")
gt_aha'''),
code('''g = gt_aha.set_index("quantity")
display(Markdown(
    f"**评估**：直接差距 {g.at['naive_gap_pp', 'estimate']:.1f}pp 里，真实因果效应只有 {g.at['adjusted_att_pp', 'truth']:.1f}pp，"
    f"选择偏差约 {g.at['true_selection_pp', 'truth']:.1f}pp。回归控制后的 {g.at['adjusted_att_pp', 'estimate']:.1f}pp "
    f"仍比真值高 {g.at['adjusted_att_pp', 'bias_pp']:.1f}pp——印证了 §4 的判断：观察数据 + 回归只能缩小偏差，消除不了，"
    "上线决策要靠实验。"))'''),
code('''upsert_key_numbers(rows_from_specs(NB03_SPECS))
print(f"已写入 {len(NB03_SPECS)} 个关键数字 → {C.KEY_NUMBERS_PATH.relative_to(C.ROOT)}")'''),

md("## 7. 所以呢\n\n结论只依据 §1–§5 的业务数据分析；§6 的真值对照只用来评估方法本身。"),
code('''p = profile.set_index("aha")
rows = [
    ("aha 候选：72 小时内 首充 + 生物识别 + 恢复备份",
     f"三件都做 D30 {e.at['naive', 'd30_aha']:.1%} vs 其他 {e.at['naive', 'd30_non_aha']:.1%}；只做首充 {cb.at['首充', 'retention']:.1%}"
     f" ≈ 一件没做 {cb.at['一件都没做', 'retention']:.1%}；W4 口径下三件都做仍最高",
     "新手引导把三件事做成一个清单（进度条），而不是只推首充",
     "方向正确，但幅度要等实验",
     f"只有 {e.at['naive', 'aha_rate']:.1%} 的人做完，组合定义是在同一份数据上挑出来的，有过拟合风险"),
    ("直接差距不能当成因果效应",
     f"aha 组 72 小时内打开 {p.at[1, 'sessions_72h_mean']:.1f} 次 vs {p.at[0, 'sessions_72h_mean']:.1f} 次；"
     f"控制投入度后 ATT 从 {e.at['naive', 'att_pp']:.1f}pp 降到 {e.at['adjusted', 'att_pp']:.1f}pp",
     f"不要用「直接差距 {e.at['naive', 'att_pp']:.0f}pp × 推动人数」去估算引导的收益",
     "避免高估新手引导改版的收益、过度投入",
     "回归同时存在看不见的混杂（偏高）和坏控制（偏低），给不出可靠的因果数字"),
    ("用鼓励式实验验证",
     f"完成率 +10pp、真实效果 10pp 时每组 {r10['n_per_arm']:,} 人、约 {r10['days_needed']} 天；完成率 +20pp 时约 {r20['days_needed']} 天",
     "先测引导能不能拉动完成率（短周期），再跑 D30 正式实验，用 ITT ÷ uptake 还原因果效应",
     "拿到能用于预算决策的因果效应",
     f"10pp 只是示例情景（真实效应只有 5pp 时要约 {r5['days_needed']} 天，不可行）；实验周期长（D30 要再等 30 天）；"
     "激励本身（免手续费）也可能直接影响留存，需要单独的对照组"),
]
display(Markdown(so_what_table(rows, "so_what_03_activation.csv")))'''),
]
write(cells, "03_activation.ipynb")
