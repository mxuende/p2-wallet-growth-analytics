"""生成 notebooks/01_retention_incident.ipynb（未执行；执行和其余 notebook 一起由 run_all.py 完成）。"""
from common import DATA_NOTE, SETUP, code, md, write

cells = [
md("""
# 01 留存排查：流失怎么定义、新用户 D1 为什么掉了、大跌周是不是产品问题

""" + DATA_NOTE + """

| # | 业务问题 | 本节 | 方法 |
|---|---|---|---|
| 1 | "流失"该定义成连续几天不打开？ | §1 | 回流概率曲线：拐点法 vs 业务阈值法 |
| 2 | 4 月新用户次日留存（D1）变差：从哪天开始？谁？哪个环节？为什么？损失多少？ | §2 | 每日监控（滞后基线）→ 逐层下钻 → 反事实基线量化 |
| 3 | 3 月有一周 DAU 掉了三成，是产品出了问题吗？ | §3 | 先看市场指数定位 → 分组普遍性检验 → 行为变化 |
"""),
md("## 0. 准备工作"),
code(SETUP + '''

from src.analysis import charts_retention as CH
from src.analysis.incident_drilldown import (alert_runs, cells_table, compare_by, daily_signup_cohorts,
                                             detect_incident, error_code_shift, funnel_compare, impact, monitor,
                                             root_cause, version_scan)
from src.analysis.incident_response import response_scenarios
from src.analysis.key_number_specs import NB01_SPECS
from src.analysis.market_shock import behavior_change, breadth_summary, indexed_series, segment_change, shock_window
from src.analysis.retention import churn_k_table, marginal_drop_pp'''),

md("""
## 1. 流失定义：连续多少天不打开算"流失"？

**为什么不能拍脑袋**：定义太短（比如 3 天），出门旅行几天的人也被算成流失，召回券发给了本来就会回来的人；
定义太长（比如 60 天），等确认流失时他可能已经卸载了，召回不回来。

**看数据**：`sql/08_return_curve.sql` 已经算好了回流概率曲线 P(k) =「已经连续沉默 k 天的人，之后 14 天内回来的比例」。
- 口径：每段"沉默区间"算一次（一个人可以沉默、回来、再沉默）；只统计之后 14 天能完整观察到的区间（右删失处理）。
- 14 天和召回实验的主指标同口径，方便后面直接对照。

**两种选 k 的方法**：
1. **拐点法**：找曲线"从陡变平"的点。但如果拐点位置随画图范围移动，说明曲线根本没有明显拐点。
2. **业务规则法**：最小的 k，使 P(k) < 20%。含义：被判为流失的人里，至少 80% 两周内不会自己回来——
   召回预算至少八成花在"不发就不回来"的人身上。20% 是业务取舍（假设），放在 `config.CHURN_RETURN_THRESHOLD`，可以改。
"""),
code('''curve = pd.read_csv(C.TABLES_DIR / "sql_08_return_curve.csv")
k_table = save_table(churn_k_table(curve, C.CHURN_RETURN_THRESHOLD, reference_k=C.CHURN_INACTIVE_DAYS),
                     "churn_k_selection.csv")
k_table'''),
md("多等一天，回流概率还能再降多少？如果曲线有明显拐点，降幅会在某处突然变小；这里是**逐渐**变小的："),
code('''marginal = marginal_drop_pp(curve)
marginal[marginal["inactive_days_k"].isin([2, 5, 10, 15, 19, 20, 25, 30, 40, 50, 60])]'''),
code('''pick = k_table.set_index("method")
K, P_K = int(pick.at["threshold_rule", "k"]), pick.at["threshold_rule", "p_return_14d"]
knees = [int(pick.at[f"knee_k_max_{m}", "k"]) for m in (30, 45, 60)]
P_ENTRY = pick.at["experiment_entry_rule", "p_return_14d"]
fig = CH.plot_return_curve(
    curve, k_table, C.CHURN_RETURN_THRESHOLD,
    title=f"沉默满 {K} 天后，14 天内自己回来的人降到 {C.CHURN_RETURN_THRESHOLD:.0%} 以下 → 流失定义 k = {K}",
    subtitle="回流概率曲线（sql_08，只含之后 14 天可完整观察的沉默区间）；灰点：拐点位置随范围移动 → 曲线没有明显拐点")
show(fig, "fig01_return_curve.png")
display(Markdown(
    f"**结论**：拐点法在只看 k≤30 / 45 / 60 时分别给出 k = {knees[0]} / {knees[1]} / {knees[2]}——拐点跟着画图范围走，"
    f"说明曲线是平滑下降的（近似幂律），**没有明显拐点**，用它定义流失不可靠。改用业务规则：最小的 k 使 14 天回流率 "
    f"< {C.CHURN_RETURN_THRESHOLD:.0%}，得到 **k = {K} 天**（P = {P_K:.1%}）。召回实验在实验前定的入组规则是 "
    f"{C.CHURN_INACTIVE_DAYS} 天（P = {P_ENTRY:.1%}），比 k 更严一点，所以实验人群全部满足本定义的「已流失」，两者不矛盾。"))'''),
md("""
**局限**：
- 曲线按"沉默区间"计数，活跃用户沉默/回来的次数多，对曲线的贡献也多；按"人"算会略有不同。
- 曲线混合了全部时期（包括大跌周）；k 是**全局**定义，不同渠道/价值层的曲线不一样（例如高价值用户沉默更久也可能回来），
  做精细化运营时可以分层定义。
- 结论已写入 `docs/metrics_dictionary.md` 第 4 节。
"""),

md("""
## 2. 版本事故：新用户 D1 掉了，怎么查？

标准下钻顺序：**整体 → 系统 → 注册方式 → App 版本 → 漏斗的哪一步 → 错误码**，最后用反事实基线量化损失。

### 2.1 每日监控：哪天开始、哪个格子出问题？

按"开始注册当天"分组，每天、每个「系统 × 注册方式」格子算两个指标，和**滞后基线**（14–42 天前的合并比率）比，
z ≤ −3（比基线低 3 个标准误以上）就告警：
- **注册完成率** = 完成注册 / 开始注册：当天就能算，是领先指标；
- **D1 活跃 / 开始注册**：第二天才能算，但它才是业务关心的"留存"，同时包含"没注册成功"和"注册了第二天没来"两种损失。

基线为什么跳过最近两周：事故持续 10 天的话，滚动基线会被事故一起拉低，告警越来越迟钝（自查复盘后发现，第一版就是这样漏报的）。
"""),
code('''daily = daily_signup_cohorts(con)
mon_completion = monitor(daily, "registered", "started")
mon_d1 = monitor(daily, "d1_users", "started")
runs = save_table(pd.concat([alert_runs(mon_completion).assign(metric="completion_rate"),
                             alert_runs(mon_d1).assign(metric="d1_per_start")], ignore_index=True),
                  "incident_alert_runs.csv")
runs'''),
code('''from scipy import stats
n_checks = int(mon_completion["baseline"].notna().sum())
display(Markdown(
    f"**怎么读**：z ≤ −3 的单侧误报概率约 {stats.norm.cdf(-3):.2%}，完成率监控一共做了 {n_checks} 次日检查，"
    f"纯随机也会有约 {n_checks * stats.norm.cdf(-3):.1f} 次误报——所以**只告警一天的段不当真**，"
    "连续多天、且其他格子同期正常的段才是局部事故。"))
inc = detect_incident(daily)
inc'''),
code('''releases = con.execute("SELECT * FROM app_releases ORDER BY release_ts").df()
near = releases[(releases["release_ts"].dt.normalize() >= inc["start"] - pd.Timedelta(days=1))
                & (releases["release_ts"].dt.normalize() <= inc["end"] + pd.Timedelta(days=1))]
near   # 告警段起止日附近的发布记录（app_releases 是业务表，可以用）'''),
md("### 2.2 逐层下钻：整体 → 系统 → 注册方式\n\n每层按「损失的 D1 人数」= 窗口内人数 ×（基线比率 − 窗口比率）排序，挑损失最大的分支往下钻。"
   "基线 = 同一人群在告警段**前后各 14 天**的水平。"),
code('''lvl1 = compare_by(daily, inc, "device_os")
os_top = lvl1.iloc[0]["value"]
lvl2 = compare_by(daily, inc, "signup_method", {"device_os": os_top})
method_top = lvl2.iloc[0]["value"]
drill = pd.concat([compare_by(daily.assign(all="全体新用户"), inc, "all").assign(level="0 整体"),
                   lvl1.assign(level="1 系统"), lvl2.assign(level=f"2 注册方式（{os_top} 内）")], ignore_index=True)
drill = save_table(drill[["level"] + [c for c in drill.columns if c != "level"]], "incident_drill_path.csv")
drill'''),
md("### 2.3 版本：是这个版本的问题吗？\n\n同一格子按「注册时版本」比（全时段），再看**同一版本在另一个系统上**是否正常。"),
code('''versions = save_table(version_scan(daily, os_top, method_top), "incident_version_scan.csv")
versions'''),
md("""
只有 Android + 手机号 + 3.2.0 明显偏低；**iOS 的 3.2.0 手机号注册完全正常**——所以不是"整个 3.2.0 版本"坏了，
而是 Android 端这次构建里和**短信验证码**相关的部分（发布说明写的正是"注册流程改版（验证码模块升级）"）。
注意：新装用户总是拿到当时的最新版，所以"版本"和"时间"是绑在一起的，单看版本分不清是版本问题还是那几天的问题；
同期 iOS、Android 邮箱注册都正常，排除了"那几天整体变差"的解释。
"""),
md("### 2.4 漏斗：卡在哪一步？"),
code('''funnel = save_table(funnel_compare(daily, inc), "incident_funnel.csv")
funnel'''),
md("### 2.5 错误码：为什么验证失败？"),
code('''errors = save_table(error_code_shift(con, daily, inc), "incident_error_codes.csv")
top = errors.iloc[0]
fig = CH.plot_error_codes(
    errors, title=f"新错误码 {top['error_code']} 从 0 涨到每百人 {top['per_100_started_window']:.0f} 次：验证码超时是主因",
    subtitle=f"{inc['device_os']} / {inc['signup_method']}，失败的验证码尝试按错误码拆分；基线 = 告警段前后各 14 天")
show(fig, "fig03_incident_error_codes.png")
errors'''),
md("### 2.6 时间线：告警段和发布记录对得上吗？"),
code('''rel = releases[(releases["device_os"] == inc["device_os"])
               & (releases["release_ts"].dt.normalize() >= inc["start"] - pd.Timedelta(days=1))
               & (releases["release_ts"].dt.normalize() <= inc["end"] + pd.Timedelta(days=1))].copy()
rel["label"] = rel["device_os"] + " v" + rel["version"]
fig = CH.plot_incident_daily(
    {"注册完成率": mon_completion, "D1 活跃 / 开始注册": mon_d1}, inc, rel,
    title=f"只有 {inc['device_os']} + 手机号注册在 {inc['start']:%m-%d} ~ {inc['end']:%m-%d} 掉了，起止正好是两次发布",
    subtitle="每天按开始注册日统计；虚线 = 该系统的版本发布时间（app_releases）")
show(fig, "fig02_incident_timeline.png")'''),
md("### 2.7 影响量化：反事实基线\n\n反事实 =「如果没有 bug，这些人会按基线水平注册和留存」。基线用同一格子前后各 14 天；"
   "再用双重差分（减去其他格子同期的变化）检查结论是否受大盘波动影响。"),
code('''imp = save_table(impact(daily, inc), "incident_impact.csv")
cells = save_table(cells_table(daily, inc), "incident_cells.csv")
imp'''),
code('''root = root_cause(con, daily, inc)
match = near[(near["device_os"] == root["device_os"]) & (near["version"] == root["app_version"])]
detection = save_table(pd.DataFrame([{
    "start": inc["start"].strftime("%Y-%m-%d"), "end": inc["end"].strftime("%Y-%m-%d"),
    "n_alert_days": inc["n_alert_days"], "min_z": inc["min_z"], **root,
    "matched_release": f"{match.iloc[0]['device_os']} v{match.iloc[0]['version']} @ {match.iloc[0]['release_ts']:%Y-%m-%d %H:%M}"}]),
    "incident_detection.csv")
v = imp.set_index("metric")["value"]
display(Markdown(
    f"**下钻结论**：{detection.at[0, 'start']} 起（与 {detection.at[0, 'matched_release']} 发布同日）"
    f"{root['device_os']} + {root['signup_method']} + v{root['app_version']} 的新用户在 **{root['funnel_step']}** 这一步"
    f"大量失败，新错误码 **{root['error_code']}**；连续告警 {inc['n_alert_days']} 天，到 {detection.at[0, 'end']} 修复版发布后恢复。"
    f"窗口内 {v['affected_started']:.0f} 人暴露在 bug 下（{v['users_with_otp_failure']:.0f} 人至少失败过一次），"
    f"注册完成率 {v['completion_rate_baseline']:.1%} → {v['completion_rate_window']:.1%}，少注册约 {v['lost_registrations']:.0f} 人；"
    f"注册成功者的 D1 也从 {v['d1_per_registered_baseline']:.1%} 降到 {v['d1_per_registered_window']:.1%}（首日体验差）。"
    f"合计少了约 **{v['lost_d1_users']:.0f} 个 D1 活跃新用户**（95% CI {v['lost_d1_users_ci_low']:.0f}–{v['lost_d1_users_ci_high']:.0f}；"
    f"双重差分口径 {v['lost_d1_users_did']:.0f}）。"))'''),
md("""
### 2.8 早发现能挽回多少？要落到具体的告警规则上

"要是早点发现就好了"必须对应一条能执行的规则。§2.1 说过单日告警可能是随机波动，所以普通规则要**累计 3 个告警日**才确认；
那就意味着前 3 天的损失是规则本身"付出"的。另一个选项是加一条**严重度快速通道**：单日 z ≤ −6（正态下单侧概率约 10⁻⁹，
正常波动几乎不可能到这里）就立即确认、呼叫值班。这个阈值来自正态尾部概率的事先论证，**不是对着这次事故调出来的**。两条规则都用全部历史检查一遍误报。
每天的损失按当天实际人数算（首日 10:00 才发版，损失偏小），不假设每天均匀；假设确认后的第二天回滚/修复生效。
"""),
code('''rs = save_table(response_scenarios(daily, mon_completion, inc), "incident_response_scenarios.csv")
r = rs.set_index("rule")
display(Markdown(
    f"**结论**：按现在的 3 个告警日规则，第 {r.at['three_alert_days', 'confirm_day_of_incident']} 天"
    f"（{r.at['three_alert_days', 'confirm_date']}）才能确认，之后回滚可避免约 {r.at['three_alert_days', 'avoidable_share']:.0%}"
    f"（{r.at['three_alert_days', 'avoidable_lost_d1_users']:.0f} 个 D1 活跃新用户）；加上快速通道，第 "
    f"{r.at['fast_path', 'confirm_day_of_incident']} 天就能确认，可避免约 {r.at['fast_path', 'avoidable_share']:.0%}"
    f"（{r.at['fast_path', 'avoidable_lost_d1_users']:.0f} 个）。快速通道在事故之外的 {r.at['fast_path', 'checks_outside_incident']} 次"
    f"历史检查里误报 {r.at['fast_path', 'false_alarms_outside_incident']} 次——值得加。"))
rs'''),

md("""
## 3. 币价大跌周：DAU 掉了三成，是产品问题吗？

产品问题和市场冲击的"指纹"不一样：

| | 产品问题（如 §2） | 市场冲击 |
|---|---|---|
| 影响范围 | 某个窄人群（系统 × 注册方式 × 版本） | 所有系统、版本、渠道、地区一起跌 |
| 时间点 | 对得上某次发布 | 对得上市场指数下跌 |
| 行为 | 卡在某个功能/步骤 | 充值变少、提现变多（用户在"跑"） |

### 3.1 只看市场指数：哪一周跌得最狠？（先不看活跃数据，避免"看着结果找原因"）
"""),
code('''win = shock_window(con)
save_table(pd.DataFrame([{"start": win["start"].strftime("%Y-%m-%d"), "end": win["end"].strftime("%Y-%m-%d"),
                          "index_change_pct": win["index_change_pct"]}]), "market_shock_window.csv")'''),
md("### 3.2 这一周活跃和资金行为怎么变？（对比前 14 天日均）"),
code('''behavior = save_table(behavior_change(con, win), "market_shock_behavior.csv")
pre_start, pre_end = win["start"] - pd.Timedelta(days=14), win["start"] - pd.Timedelta(days=1)
idx = indexed_series(con, pre_start, pre_end, win["start"] - pd.Timedelta(days=28), win["end"] + pd.Timedelta(days=28))
b = behavior.set_index("metric")["change_pct"]
fig = CH.plot_market_vs_dau(
    idx, win, title=f"DAU 和市场指数同一周下跌：DAU {b['dau']:+.0f}%，人均提现笔数 {b['withdraw_tx_per_dau']:+.0f}%",
    subtitle="两条线都换算成「大跌周前 14 天日均 = 100」，画在同一个纵轴上；灰色 = 市场指数 7 日跌幅最大的一周")
show(fig, "fig05_market_vs_dau.png")
behavior'''),
md("### 3.3 普遍性：所有分组都跌了吗？和版本事故对比\n\n左图：大跌周每个分组的 DAU 变化。"
   "「使用版本」只剩 3.1.0 一行，是因为大跌周几乎所有活跃用户都已升级到 3.1.0——**同一个版本，前两周正常、这周下跌**，版本不是原因。\n\n"
   "右图做**同口径**对比：同一个指标（新用户 D1 活跃/开始注册）、同四个「系统 × 注册方式」格子、同样的基线（窗口前后各 14 天），"
   "分别算大跌周和版本事故窗口——避免「拿 DAU 和新用户 D1 比」的质疑。"),
code('''seg = save_table(segment_change(con, win), "market_shock_segments.csv")
shock_cells = save_table(cells_table(daily, {"start": win["start"], "end": win["end"]}), "market_shock_os_method_cells.csv")
breadth = save_table(breadth_summary(seg, cells, shock_cells), "shock_vs_incident_breadth.csv")
br = breadth.set_index("event")
fig = CH.plot_breadth(
    seg, cells, shock_cells,
    title=(f"大跌周是普跌（DAU {br.at['market_shock_week', 'n_significant_drop']}/{br.at['market_shock_week', 'n_segments']} 个分组、"
           f"新用户 D1 {br.at['market_shock_week_cells', 'n_significant_drop']}/{br.at['market_shock_week_cells', 'n_segments']} 个格子显著下跌），"
           f"版本事故只砸一个格子（{br.at['app_release_incident', 'n_significant_drop']}/{br.at['app_release_incident', 'n_segments']}）"),
    subtitle="点 = 变化，横线 = 95% CI；左：DAU（大跌周 vs 前 14 天日均）；右：新用户 D1/开始注册（窗口 vs 前后 14 天），两件事同口径")
show(fig, "fig04_shock_vs_incident_breadth.png")
sc, ic = br.loc["market_shock_week_cells"], br.loc["app_release_incident"]
display(Markdown(
    f"**同口径**（新用户 D1/开始注册，同四个格子）：大跌周 {sc['n_significant_drop']}/{sc['n_segments']} 个格子显著下降，"
    f"点估计 {sc['min_change']:+.1f} ~ {sc['max_change']:+.1f}pp{'，全部为负' if sc['max_change'] < 0 else ''}；"
    f"版本事故只有 {ic['n_significant_drop']}/{ic['n_segments']} 个，点估计 {ic['min_change']:+.1f} ~ {ic['max_change']:+.1f}pp。"))
breadth'''),
md("""
**结论**：大跌周的下跌同时出现在两个系统、所有渠道、所有地区、两种注册方式和同一个 App 版本上，而且和市场指数同一周发生；
同口径的新用户 D1 也是多数格子一起跌（见上方的同口径对比）。人均充值笔数大降、人均提现笔数大涨——这是用户对市场的反应，不是 bug。
版本事故则只出现在一个格子里，其余格子毫无变化。
**所以排查"指标下跌"的第一步是问：是所有人一起跌，还是某个人群在跌？** 前者先看外部（市场、节假日、竞品），后者顺着人群下钻找产品原因。

（空投渠道跌得最多，部分是因为第 1 次空投活动 2 月中旬刚结束，这批用户本来就在快速流失——基期并不"干净"，是这个对比的局限。）
"""),

md("""
## 4. 写入指标字典

`docs/metrics_dictionary.md` 第 4 节「流失定义」已用 §1 的结果写入（k 的取值、依据、局限，数字出处 `outputs/tables/churn_k_selection.csv`）。
版本事故的监控口径（滞后基线 + z 检验 + 连续多天）可以直接沉淀成线上的每日告警规则。
"""),

md("""
## 5. 与真值对照（只有模拟数据才能做）

**以下是评估环节**：上面的分析全程只用业务表。这里才第一次读取模拟器的标准答案（`gt` schema，统一通过 `src/analysis/gt_eval.py`），
检查方法找没找对、估得准不准。真实工作中没有这一步。
"""),
code('''from src.analysis import gt_eval

gt_detect = save_table(gt_eval.detection_compare(con, inc, root), "gt_eval_incident_detection.csv")
gt_detect'''),
code('''save_table(gt_eval.impact_compare(con, imp), "gt_eval_incident_impact.csv")'''),
code('''save_table(gt_eval.shock_compare(con, win, behavior), "gt_eval_market_shock.csv")'''),
md("""
**评估**：GT2 的发布日、修复日、系统、注册方式、版本、漏斗步骤、错误码全部找对；注册完成率和 D1 的基线几乎一致，
事故期的估计和真值差 1–3pp（真值按"受影响时段"精确到小时，我们按自然日切窗口，04-08 上午和 04-18 上午的正常注册混在窗口里，
所以我们的事故期指标略好于真值）。GT6 的大跌周起止日和三项影响幅度与真值一致。
"""),
code('''upsert_key_numbers(rows_from_specs(NB01_SPECS))     # 关键数字：按"表 + 行 + 列"从上面存好的 CSV 里读
print(f"已写入 {len(NB01_SPECS)} 个关键数字 → {C.KEY_NUMBERS_PATH.relative_to(C.ROOT)}")'''),

md("## 6. 所以呢\n\n结论只依据 §1–§3 的业务数据分析；§5 的真值对照只用来评估方法本身。"),
code('''d = detection.iloc[0]
rows = [
    ("流失定义取 k = %d 天" % K,
     f"回流曲线没有明显拐点（拐点随范围在 {knees[0]}–{knees[2]} 天移动）；沉默 {K} 天后 14 天自然回流率 {P_K:.1%} < {C.CHURN_RETURN_THRESHOLD:.0%}",
     f"指标字典、流失预警、召回人群统一用「连续 {K} 天没有 app_open」",
     "召回预算至少八成花在不发就不会回来的人身上；各团队口径一致",
     "全局定义；不同价值层的回流曲线不同，精细运营可分层定义；阈值 20% 是业务假设"),
    ("4 月 D1 下降来自 Android 短信验证码 bug",
     f"{d['start']} 起 {d['device_os']}/{d['signup_method']}/v{d['app_version']} 完成率告警 {d['n_alert_days']} 天；{d['funnel_step']} 转化 "
     f"{funnel.iloc[1]['rate_baseline']:.1%}→{funnel.iloc[1]['rate_window']:.1%}；新错误码 {d['error_code']}；iOS 同版本正常",
     "把「每日 × 系统 × 注册方式」完成率监控（滞后基线、z≤−3、累计 3 个告警日）上线为告警，并加「单日 z≤−6 立即呼叫值班」"
     "的快速通道；短信通道变更走灰度发布，先放 5% 安卓用户",
     f"本次共少了约 {v['lost_d1_users']:.0f} 个 D1 活跃新用户、{v['lost_registrations']:.0f} 个注册；按 3 个告警日规则确认后回滚可避免约 "
     f"{r.at['three_alert_days', 'avoidable_share']:.0%}，加快速通道可避免约 {r.at['fast_path', 'avoidable_share']:.0%}",
     "按自然日切窗口，首尾两天混入了正常时段；假设确认后次日即回滚；快速通道阈值 z≤−6 是按正态尾部概率事先定的、不是对着这次事故调的，但只在半年历史上验证过误报；"
     "新用户首日体验差的长期影响（D7、D30）未量化"),
    ("大跌周 DAU 下跌是市场冲击，不是产品问题",
     f"DAU {br.at['market_shock_week', 'n_significant_drop']}/{br.at['market_shock_week', 'n_segments']} 个分组显著下跌，与市场指数同周；"
     f"同口径新用户 D1 {br.at['market_shock_week_cells', 'n_significant_drop']}/4 个格子显著下跌（版本事故 "
     f"{br.at['app_release_incident', 'n_significant_drop']}/4）；"
     f"人均充值 {b['deposit_tx_per_dau']:+.0f}%、人均提现 {b['withdraw_tx_per_dau']:+.0f}%",
     "指标下跌先做「普遍性检查」：普跌先看外部因素，局部跌才下钻查产品；市场大跌时推送风险提示/稳定币理财，而不是排查 bug",
     "避免把市场波动误判成产品事故而浪费排查资源，也避免把产品事故归咎于市场",
     "只对比了前 14 天；空投用户本来就在流失，基期不完全干净；没有模拟竞品、节假日等其他外部因素"),
]
display(Markdown(so_what_table(rows, "so_what_01_retention_incident.csv")))'''),
]
write(cells, "01_retention_incident.ipynb")
