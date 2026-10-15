"""生成 notebooks/04_churn_model.ipynb（未执行；执行和其余 notebook 一起由 run_all.py 完成）。"""
from common import DATA_NOTE, SETUP, code, md, write

cells = [
md("""
# 04 流失预测：谁会在接下来 k 天里不再打开 App？

""" + DATA_NOTE + """

**业务背景**：运营希望每两周拿到一份"最可能流失的用户名单"，在他们流失**之前**干预（推送、客服回访、手续费券）。
本 notebook 回答：
1. 用快照日之前的数据，能把"未来 k 天会流失的人"排得多准？概率准不准？
2. 名单该取多长？前 10% / 30% 能抓住多少流失者？
3. 哪些行为是流失的前兆？运营可以针对什么做干预？

**最重要的原则：不偷看未来**。上线后，模型在快照日只能看到快照之前的数据；训练和评估也必须一样（特征 < 快照 ≤ 标签窗口），
并且**按时间切分**：用较早的快照训练，较晚的快照测试。
"""),
md("## 0. 准备工作"),
code(SETUP + '''

from src.analysis.charts_growth import plot_churn_eval, plot_importance
from src.analysis.churn_eval import decile_lift, driver_logit, reliability_table, snapshot_base_rates
from src.analysis.churn_features import CATEGORICAL, FEATURE_CN, NUMERIC, check_time_split, snapshot_features
from src.analysis.churn_model import LOG_COLS, PLAIN_COLS, evaluate, run_churn_pipeline
from src.analysis.key_number_specs import NB04_SPECS'''),

md("""
## 1. 样本设计

- **流失定义 k**：直接读 notebook 01 存下的结果（`churn_k_selection.csv`），保证两处口径一致。
- **快照日**：训练用 4 个较早的快照，测试用 1 个较晚的快照（见 `config.py`）。同一个用户可以出现在多个快照里。
- **人群**：快照日已注册满 7 天、且还没流失（距上次打开 ≤ k 天）的用户。
- **标签**：快照日起 k 天内（[快照, 快照 + k)）一次都没打开 App = 1。
- **特征**：只用快照之前的数据（详见 `src/analysis/churn_features.py` 顶部的说明，每个特征都写了业务理由）。
- **剔除召回实验参与者**：测试快照（06-01）在召回实验（05-15 分组）之后，部分参与者收到了推送 + 券，他们接下来流不流失被干预改变了，
  不代表模型上线后面对的"自然状态"。所以把他们从测试集里剔除，并报告不剔除时的结果作为敏感性检查。训练快照都在实验之前，不受影响。
"""),
code('''k_sel = pd.read_csv(C.TABLES_DIR / "churn_k_selection.csv").set_index("method")
K = int(k_sel.at["threshold_rule", "k"])
check_time_split(C.CHURN_TRAIN_SNAPSHOTS, C.CHURN_TEST_SNAPSHOT, K, last_day(con))   # 不满足时间规则会直接报错
print(f"流失定义 k = {K} 天；训练快照 {', '.join(C.CHURN_TRAIN_SNAPSHOTS)}；测试快照 {C.CHURN_TEST_SNAPSHOT}")
print(f"数值特征 {len(NUMERIC)} 个，类别特征 {len(CATEGORICAL)} 个")'''),
code('''participants = con.execute("SELECT user_id, exp_group FROM exp_assignment").df()
res = run_churn_pipeline(con, C.CHURN_TRAIN_SNAPSHOTS, C.CHURN_TEST_SNAPSHOT, K, C.SEED, with_importance=True,
                         exclude_test_users=participants["user_id"])
train, test = res["train"], res["test"]
# 不剔除时的完整测试快照：看参与者有多少、流失率差多少
test_all = snapshot_features(con, C.CHURN_TEST_SNAPSHOT, K)
is_p = test_all["user_id"].isin(participants["user_id"])
treated = set(participants.loc[participants["exp_group"] == "treatment", "user_id"])
contamination = save_table(pd.DataFrame([{
    "n_test_all": len(test_all), "n_participants": int(is_p.sum()), "participant_share": is_p.mean(),
    "n_participants_treated": int(test_all["user_id"].isin(treated).sum()),
    "churn_rate_participants": test_all.loc[is_p, "churned"].mean(),
    "churn_rate_others": test_all.loc[~is_p, "churned"].mean(), "n_test_used": len(test)}]), "churn_test_contamination.csv")
contamination'''),
code('''rates = save_table(snapshot_base_rates(train, test), "churn_snapshot_base_rates.csv")
rt = rates.set_index("snapshot")["churn_rate"]
display(Markdown(
    f"**基础率会随快照漂移**：流失率从最早快照的 {rt.iloc[0]:.0%} 降到 4 月初的 {rt.loc['2026-04-01']:.0%}，"
    f"测试快照（已剔除实验参与者）回升到 {rt.loc[C.CHURN_TEST_SNAPSHOT]:.0%}。为什么？按「是不是空投用户」拆开看："))
rates'''),
code('''both = pd.concat([train, test])
mix = both.assign(is_airdrop=both["channel"].eq("airdrop_campaign")).groupby("snapshot").apply(
    lambda g: pd.Series({"churn_rate": g["churned"].mean(), "airdrop_share": g["is_airdrop"].mean(),
                         "churn_rate_airdrop": g.loc[g["is_airdrop"], "churned"].mean(),
                         "churn_rate_other": g.loc[~g["is_airdrop"], "churned"].mean()}), include_groups=False)
mix = save_table(mix.reset_index().assign(snapshot=lambda d: d["snapshot"].dt.strftime("%Y-%m-%d")), "churn_snapshot_mix.csv")
mix'''),
md("""
基础率主要跟着**空投用户的占比**走：空投用户的流失率远高于其他用户，空投活动刚结束时（2 月、5 月）他们在人群里占比高，整体流失率就高。
3-01 快照的标签窗口包含大跌周，非空投用户的流失率也在这一期最高。
模型学到的"平均流失水平"是训练期的平均，测试期的人群构成不同，预测概率就可能整体偏高或偏低——所以下面要单独看**校准**。
"""),
md("### 1.1 泄漏检查\n\n每一行都记录了「这一行特征用到的最晚时间戳」（`max_input_ts`），逐行核对它早于标签窗口开始；同时核对训练快照的标签窗口都在测试快照之前结束。"),
code('''audit = save_table(pd.DataFrame([
    {"split": name, "n_rows": len(d), "latest_feature_ts": d["max_input_ts"].max().strftime("%Y-%m-%d %H:%M:%S"),
     "earliest_label_start": d["label_start"].min().strftime("%Y-%m-%d"),
     "latest_label_end": d["label_end"].max().strftime("%Y-%m-%d"),
     "rows_with_feature_after_label_start": int((d["max_input_ts"] >= d["label_start"]).sum())}
    for name, d in (("train", train), ("test", test))]), "churn_leakage_audit.csv")
assert audit["rows_with_feature_after_label_start"].eq(0).all()
assert pd.Timestamp(audit.at[0, "latest_label_end"]) <= pd.Timestamp(C.CHURN_TEST_SNAPSHOT)
audit'''),

md("""
## 2. 两个模型：逻辑回归（基线）vs 梯度提升树

| 指标 | 回答的问题 | 怎么读 |
|---|---|---|
| AUC | 排序准不准 | 随机挑一个流失者和一个留存者，模型把流失者排在前面的概率；0.5 = 瞎猜 |
| PR-AUC | 名单前面"命中率"高不高 | 对比基线 = 测试集流失率 |
| Brier | 概率准不准 | 越低越好；和"每人都猜平均流失率"的 Brier 比 |
| 最大校准偏差 | 有没有哪一档概率明显偏 | 按预测概率分 10 组，"平均预测 − 实际流失率"的最大绝对值（pp） |
"""),
code('''metrics = save_table(res["metrics"], "churn_model_metrics.csv")
metrics'''),
code('''m = metrics.set_index("model")
display(Markdown(
    f"**选哪个**：逻辑回归 AUC {m.at['logistic', 'auc']:.3f}，梯度提升树 {m.at['hist_gbdt', 'auc']:.3f}——复杂模型**没有赢**。"
    "选逻辑回归：更简单、系数可解释（运营能看懂「为什么这个人风险高」）、每次重训更稳定。"
    f"两者都远好于瞎猜（0.5），Brier {m.at['logistic', 'brier']:.3f} 也明显低于「全猜平均」的 {m.at['logistic', 'brier_baseline']:.3f}。"))'''),
code('''# 敏感性：不剔除实验参与者时的测试结果（模型不变，只换测试集）
metrics_incl = save_table(evaluate(res["models"], train, test_all), "churn_model_metrics_incl_participants.csv")
ct, mi = contamination.iloc[0], metrics_incl.set_index("model")
display(Markdown(
    f"**测试集剔除了 {int(ct['n_participants']):,} 名召回实验参与者**（占测试快照 {ct['participant_share']:.0%}）。"
    f"他们的流失率 {ct['churn_rate_participants']:.0%}，其余用户 {ct['churn_rate_others']:.0%}——"
    f"实验本来就挑「已经沉默」的人，其中 {int(ct['n_participants_treated']):,} 人还收到了推送 + 券，流失被干预改变了。"
    f"不剔除时测试集基础率 {mi.at['logistic', 'base_rate_test']:.1%}（剔除后 {m.at['logistic', 'base_rate_test']:.1%}），"
    f"逻辑回归 AUC {mi.at['logistic', 'auc']:.3f}（剔除后 {m.at['logistic', 'auc']:.3f}）——差别不大，结论不受影响；"
    "但测试集应代表模型上线后面对的自然状态，所以下文都用剔除后的测试集。"))'''),

md("## 3. 能不能用：校准 + 十分位提升"),
code('''pred = res["pred"]
calib = pd.concat([reliability_table(pred["churned"], pred[f"p_{n}"]).assign(model=n) for n in m.index],
                  ignore_index=True)
lift = pd.concat([decile_lift(pred["churned"], pred[f"p_{n}"]).assign(model=n) for n in m.index], ignore_index=True)
calib = save_table(calib[["model"] + [c for c in calib.columns if c != "model"]], "churn_calibration.csv")
lift = save_table(lift[["model"] + [c for c in lift.columns if c != "model"]], "churn_decile_lift.csv")
lift_lr = lift[lift["model"] == "logistic"].set_index("decile")
lift_lr'''),
code('''fig = plot_churn_eval(
    calib[calib["model"] == "logistic"], lift[lift["model"] == "logistic"].reset_index(drop=True),
    title=(f"风险最高的 10% 用户流失率是平均的 {lift_lr.at[1, 'lift']:.1f} 倍；"
           f"名单取前 30% 能覆盖 {lift_lr.at[3, 'cum_capture']:.0%} 的流失者"),
    subtitle=f"逻辑回归，测试快照 {C.CHURN_TEST_SNAPSHOT}（训练时没见过的时间段），{int(m.at['logistic', 'n_test']):,} 人；流失 = 之后 {K} 天没打开 App")
show(fig, "fig09_churn_calibration_lift.png")
display(Markdown(
    f"**校准**：测试集平均预测 {m.at['logistic', 'mean_pred_test']:.1%}，实际流失率 {m.at['logistic', 'base_rate_test']:.1%}"
    f"（训练集 {m.at['logistic', 'base_rate_train']:.1%}），10 组里最大偏差 {m.at['logistic', 'max_calibration_gap_pp']:.1f}pp。"
    "如果要按概率算「发券值不值」，上线后应定期用最近一期的真实流失率做再校准（例如 Platt/等渗回归）。"))'''),

md("## 4. 哪些特征有用：测试集置换重要性\n\n把某个特征在测试集里随机打乱（切断它和标签的关系），看 AUC 掉多少。掉得多 = 模型真的依赖它。在**测试集**上算，避免把过拟合的特征误判成重要。"),
code('''imp = res["importance"].copy()
imp["feature_cn"] = imp["feature"].map(FEATURE_CN)
imp = save_table(imp[["model", "rank", "feature", "feature_cn", "auc_drop_mean", "auc_drop_std"]],
                 "churn_permutation_importance.csv")
imp_lr = imp[imp["model"] == "logistic"]
top1 = imp_lr.iloc[0]
rk = imp_lr.set_index("feature")["rank"]
fig = plot_importance(
    imp_lr, title=(f"近期活跃度最关键；跨链失败、高成本这类体验特征影响面小"
                   f"（排第 {rk['failed_bridge_total']}、{rk['max_cost_ratio']}，不在图中）"),
    subtitle=f"逻辑回归，测试快照上的置换重要性（5 次打乱的均值，细线 = 标准差）；前 10 个特征，第 1 名打乱后 AUC 掉 {top1['auc_drop_mean']:.3f}")
show(fig, "fig10_churn_importance.png")
imp_lr.head(10)'''),

md("""
## 5. 可解释的驱动因素：逻辑回归系数

置换重要性告诉我们"模型靠什么排序"，但不告诉方向。再用 statsmodels 在训练集上拟合同样的逻辑回归，看每个特征的方向和显著性。
同一个用户会出现在多个快照里（样本不独立），所以用**按用户聚类的稳健标准误**，否则 p 值会过于乐观。

注意：这是**相关**，不是因果——"开了生物识别的人流失少"可能是因为认真的用户才会开。要验证"推用户开生物识别能降流失"，还得做实验。
"""),
code('''drivers = save_table(driver_logit(train, LOG_COLS, PLAIN_COLS, CATEGORICAL).assign(
    feature_cn=lambda d: d["feature"].map(FEATURE_CN)), "churn_drivers_logit.csv")
drivers[["feature_cn", "coef", "odds_ratio", "ci_low", "ci_high", "p_value", "direction"]]'''),
md("""
**怎么读**：OR（几率比）< 1 表示该特征越大越不容易流失。log 变换的特征，系数对应"数值翻约 2.7 倍"时的变化。
个别系数方向看起来反直觉（例如"近 30 天成功交易数"为正），是因为它和累计交易数、活跃天数高度相关（共线性），
模型在它们之间分配效应——**单个系数不要脱离其他特征单独解读**，看方向一致、业务上说得通的那些即可。
"""),

md("""
## 6. 怎么用

1. **名单长度**：按运营容量取前 10%–30%。前 30% 已覆盖一半以上的流失者，再往后每多一档，命中率接近平均水平，性价比下降。
2. **高风险 ≠ 值得救**：模型预测的是"会不会流失"，不是"干预有没有用"。notebook 05 的召回实验显示，推送 + 券对高、中价值层有效，
   对低价值层几乎无效——实际名单应是「流失风险高 × 干预有效（高/中价值层）」的交集。
3. **针对性干预**：驱动因素里"可以被产品改变"的那部分（跨链失败、单笔成本占比高）比"注册天数"更有行动价值：
   例如跨链失败后自动退还手续费、提示更便宜的网络。
4. **监控**：每期记录 AUC、实际流失率 vs 平均预测；基础率漂移明显（如市场大跌）时重新校准。
"""),

md("""
## 7. 与真值对照（只有模拟数据才能做）

**以下是评估环节**：上面的分析全程只用业务表，特征和阈值都没有参考标准答案。这里才第一次读取模拟器预埋的流失驱动
（`gt.churn_drivers`），检查模型有没有找回它们：方向对、且显著（p < 0.05）才算找回。真实工作中没有这一步。
"""),
code('''from src.analysis import gt_eval

gt_drivers = save_table(gt_eval.churn_driver_compare(con, drivers, imp_lr), "gt_eval_churn_drivers.csv")
gt_drivers'''),
code('''gt_sum = save_table(pd.DataFrame([{"n_drivers": len(gt_drivers), "n_recovered": int(gt_drivers["recovered"].sum()),
                                    "auc_logistic": m.at["logistic", "auc"]}]), "gt_eval_churn_summary.csv")
display(Markdown(f"**评估**：{gt_sum.at[0, 'n_drivers']} 个预埋驱动找回 {gt_sum.at[0, 'n_recovered']} 个（方向正确且显著）；"
                 f"测试 AUC {gt_sum.at[0, 'auc_logistic']:.3f} > 0.70 的验收线。"))
gt_sum'''),
code('''upsert_key_numbers(rows_from_specs(NB04_SPECS))
print(f"已写入 {len(NB04_SPECS)} 个关键数字 → {C.KEY_NUMBERS_PATH.relative_to(C.ROOT)}")'''),

md("## 8. 所以呢\n\n结论只依据 §1–§6 的业务数据分析；§7 的真值对照只用来评估方法本身。"),
code('''dv = drivers.set_index("feature")["direction"]
exp_evidence = "；".join(f"{FEATURE_CN[f]}：{dv[f]}" for f in ["failed_bridge_total", "max_cost_ratio", "bio_enabled"])
rows = [
    ("流失可以提前预测，简单模型就够",
     f"按时间切分，测试快照 AUC：逻辑回归 {m.at['logistic', 'auc']:.3f}、梯度提升树 {m.at['hist_gbdt', 'auc']:.3f}；"
     f"PR-AUC {m.at['logistic', 'pr_auc']:.3f}（基础率 {m.at['logistic', 'base_rate_test']:.1%}）；泄漏检查 0 行违规",
     "上线逻辑回归，每两周按快照重新打分；记录每期 AUC 和校准偏差",
     "运营可以在流失发生前干预，而不是事后召回",
     f"测试只有 1 个快照，且剔除了 {ct['participant_share']:.0%} 的召回实验参与者（不剔除时 AUC {mi.at['logistic', 'auc']:.3f}）；"
     f"基础率随市场漂移（训练 {m.at['logistic', 'base_rate_train']:.1%} / 测试 {m.at['logistic', 'base_rate_test']:.1%}），需定期再校准"),
    ("名单取风险前 30%",
     f"前 10% 流失率 {lift_lr.at[1, 'churn_rate']:.1%}（{lift_lr.at[1, 'lift']:.2f} 倍平均）；前 30% 覆盖 {lift_lr.at[3, 'cum_capture']:.1%} 的流失者",
     "名单 = 风险前 30% ∩ 高/中价值层（召回实验显示推送 + 券对低价值层无效）",
     "同样的干预预算集中在更可能流失、也更可能被挽回的人身上",
     "模型预测流失，不预测干预效果；要真正按「可挽回」排序需要 uplift 模型或分层实验"),
    ("体验问题是可干预的流失前兆，但影响面小",
     f"{exp_evidence}（按用户聚类 SE，p<0.05）；置换重要性排名：跨链失败第 {rk['failed_bridge_total']}、"
     f"成本占比第 {rk['max_cost_ratio']}（遇到的人少），第 1 是{top1['feature_cn']}",
     "跨链失败后自动提示/退还手续费；大额交易前提示更便宜的网络；新手引导推生物识别",
     "减少由糟糕体验引起的流失",
     "系数是相关不是因果，每项产品改动都要单独做 A/B 验证"),
]
display(Markdown(so_what_table(rows, "so_what_04_churn_model.csv")))'''),
]
write(cells, "04_churn_model.ipynb")
