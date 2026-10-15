"""生成 notebooks/02_channel_quality.ipynb（未执行；执行和其余 notebook 一起由 run_all.py 完成）。"""
from common import DATA_NOTE, SETUP, code, md, write

cells = [
md("""
# 02 渠道质量：便宜的渠道是不是好渠道？预算该怎么挪？

""" + DATA_NOTE + """

**业务背景**：市场团队按"获客成本（CAC）最低"给渠道排名，空投活动最便宜。但买来的用户如果不留存、不交易、
充了值马上提走，再便宜也是亏的。本 notebook 回答：
1. 每个付费渠道花 1 美元买量，90 天内收回多少净手续费（LTV/CAC）？
2. 哪些渠道有"羊毛用户"的痕迹？
3. 如果把表现最差渠道的一半预算挪走，能多赚多少？前提假设是什么？
"""),
md("## 0. 准备工作"),
code(SETUP + '''

from src.analysis.channel_quality import budget_scenario, channel_ltv_cac, quality_signals
from src.analysis.charts_growth import CHANNEL_CN, plot_channel
from src.analysis.key_number_specs import NB02_SPECS'''),

md("""
## 1. 口径（先把分子分母说清楚）

| 指标 | 定义 | 为什么这样定 |
|---|---|---|
| CAC | 渠道买量总花费 ÷ **完成注册**人数 | 放弃注册的人也花了钱，所以花费含他们；分母用注册数，否则会低估 CAC |
| LTV（代理） | 注册后 90 天（第 0–89 天）的人均**净**手续费 = Σ(fee_usd − coupon_discount_usd) ÷ 注册人数 | 优惠券是手续费减免，平台实际只收到净额；钱包的主要收入是手续费 |
| LTV/CAC | LTV ÷ CAC | > 1：90 天内回本 |
| 只用"看满 90 天"的人 | 注册日 ≤ 数据截止日 − 89 天 | 晚注册的人只观察了一部分，算进来会低估 LTV（右删失）。CAC 也只用同一批人，分子分母同口径 |

自然流量（organic）没有买量花费，CAC = 0，不算比值，只作为留存/质量的对照组。
"""),
code('''ltv90 = save_table(channel_ltv_cac(con, C.LTV_WINDOW_DAYS), "channel_ltv_cac_90d.csv")
cutoff = ltv90.at[0, "cohort_cutoff"]
print(f"纳入的注册日期：{C.SIM_START} ~ {cutoff}（之后注册的人还没看满 {C.LTV_WINDOW_DAYS} 天）")
ltv90[["channel", "registered", "spend_usd", "cac_per_registered_usd", "ltv_per_registered_usd", "ltv_to_cac",
       "payback", "d30_retention", "net_deposit_per_registered_usd"]]'''),
code('''t = ltv90.set_index("channel")
best, worst = t["ltv_to_cac"].idxmax(), t["ltv_to_cac"].idxmin()
cheapest = t["cac_per_registered_usd"].where(t["spend_usd"] > 0).idxmin()
fig = plot_channel(
    ltv90,
    title=(f"最便宜的{CHANNEL_CN[cheapest]}不是最赚钱的；{CHANNEL_CN[worst]} 90 天只收回 "
           f"{t.at[worst, 'ltv_to_cac']:.0%} 成本，{CHANNEL_CN[best]}收回 {t.at[best, 'ltv_to_cac']:.1f} 倍"),
    subtitle=f"注册日 ≤ {cutoff}（看满 90 天）的用户；LTV = 90 天人均净手续费（扣除优惠券减免）；自然流量无买量成本，不在图中")
show(fig, "fig06_channel_ltv_cac.png")'''),
md("""
**窗口长度会改变结论**：同样的算法只看 30 天（cohort 放宽到注册日 ≤ 截止日 − 29 天），所有渠道都还没回本，排名也不同——
KOL 用户早期交易多，邀请用户贡献来得慢一些。所以"按 30 天 ROI 砍渠道"会误伤长期价值高的渠道。
"""),
code('''ltv30 = save_table(channel_ltv_cac(con, 30), "channel_ltv_cac_30d.csv")
pd.DataFrame({"LTV30/CAC": ltv30.set_index("channel")["ltv_to_cac"],
              "LTV90/CAC": t["ltv_to_cac"]}).dropna().sort_values("LTV90/CAC", ascending=False).round(3)'''),

md("""
## 2. 质量信号：哪里有"羊毛用户"的痕迹？

LTV/CAC 是平均数，看不出用户"是怎么来的"。再看两个行为信号（注册后 30 天，只含看满 30 天的人）：
- **快进快出**：充过值的人里，30 天内提走 ≥ 80% 充值金额的比例——为了拿奖励充值、拿到就走；
- **做完任务就消失**：注册后第 8–29 天一次都没打开 App 的比例。
"""),
code('''quality = save_table(quality_signals(con), "channel_quality_signals.csv")
q = quality.set_index("channel")
quality'''),
code('''others = q.drop(index="airdrop_campaign")
display(Markdown(
    f"**空投用户**：快进快出比例 {q.at['airdrop_campaign', 'quick_cashout_share']:.1%}"
    f"（其他渠道 {others['quick_cashout_share'].min():.1%}–{others['quick_cashout_share'].max():.1%}），"
    f"第 8–29 天再没出现的比例 {q.at['airdrop_campaign', 'gone_after_d7_share']:.1%}"
    f"（其他渠道 {others['gone_after_d7_share'].min():.1%}–{others['gone_after_d7_share'].max():.1%}），"
    f"D30 留存只有 {t.at['airdrop_campaign', 'd30_retention']:.1%}。"
    f"它的 LTV/CAC（{t.at['airdrop_campaign', 'ltv_to_cac']:.2f}）> 1 主要靠 CAC 极低（${t.at['airdrop_campaign', 'cac_per_registered_usd']:.2f}），"
    "不是靠用户质量——这类用户里很可能混有一人多号的「女巫（Sybil）」账户，平均数会被它们稀释。"))'''),

md("""
## 3. 预算重分配：从社媒投放挪一半预算出去，能多赚多少？

**做法**：把 LTV/CAC 最低的社媒投放（< 1，90 天不回本）一半的预算，按现有投放比例分给邀请、KOL、应用商店搜索三个回报最高的渠道。

**最关键的假设——边际回报递减**：上面算的是**平均**回报。再多投 1 美元，买到的往往是更贵、质量更差的流量
（好位置、好博主先被买完），所以新增预算的回报会低于平均水平。我们用 efficiency =「边际回报 / 平均回报」做三档情景：
100%（不递减，最乐观）、70%、50%，并算出"打到几折就不划算"的盈亏平衡点。
"""),
code('''budget = save_table(budget_scenario(ltv90), "channel_budget_scenario.csv")
budget'''),
code('''b = budget.set_index("efficiency")
display(Markdown(
    f"**怎么读**：每 30 天挪出 ${b.at[0.7, 'moved_budget_per_30d_usd']:,.0f}。即使新增预算的边际回报只有平均的 70%，"
    f"这些钱带来的 90 天净手续费也比留在社媒投放多 ${b.at[0.7, 'net_fee_90d_change_per_30d_budget_usd']:,.0f}"
    f"（不递减时 ${b.at[1.0, 'net_fee_90d_change_per_30d_budget_usd']:,.0f}，打 5 折时 ${b.at[0.5, 'net_fee_90d_change_per_30d_budget_usd']:,.0f}）。"
    f"只有边际回报低于平均的 {b.at[0.7, 'break_even_efficiency']:.0%}，挪预算才不划算——安全边际很大。"))'''),
md("""
**落地前必须核对的风险**：

| 风险 | 为什么 | 怎么控制 |
|---|---|---|
| 渠道容量有限 | 邀请靠存量用户自发传播、KOL 博主数量有限，多给钱不一定买得到同质量的量 | 分批加预算（每次 +20%），每批看 30 天回报再决定下一批 |
| 边际回报递减 | 上表已用三档情景覆盖；真实折扣要靠实验测 | 地区/时间分组做预算实验（一部分地区加预算、一部分不加），直接测边际回报 |
| 空投的女巫风险 | 空投"看起来回本"，但快进快出和一次性用户比例最高，平均数里混着薅羊毛账户 | 空投暂不加预算；奖励发放加反女巫规则（设备/IP 聚类、充值资金来源、延迟发放）后再评估 |
| LTV 只是代理 | 只算了 90 天手续费，没有利息、兑换价差等其他收入，也没有更长期的价值 | 6 个月后用 180 天窗口复核；社媒投放用户如果长期价值高，结论可能变 |
| 历史 ≠ 未来 | 1–4 月的回报包含大跌周等市场环境 | 按月滚动重算，市场环境变化大时单独看 |
"""),

md("""
## 4. 与真值对照（只有模拟数据才能做）

**以下是评估环节**：上面的分析全程只用业务表。这里才第一次读取模拟器的标准答案（`gt.channel_truth`），检查估计准不准、排名对不对。真实工作中没有这一步。
"""),
code('''from src.analysis import gt_eval

gt_channel = save_table(gt_eval.channel_compare(con, ltv90), "gt_eval_channel.csv")
gt_channel'''),
code('''gt_sum = save_table(pd.DataFrame([{"n_channels": len(gt_channel), "max_abs_error": gt_channel["abs_error"].max(),
                                    "rank_agreement": (gt_channel["rank_estimate"] == gt_channel["rank_truth"]).mean()}]),
                    "gt_eval_channel_summary.csv")
display(Markdown(f"**评估**：{gt_sum.at[0, 'n_channels']} 个付费渠道的 LTV90/CAC 估计与真值的最大误差 "
                 f"{gt_sum.at[0, 'max_abs_error']:.3f}，排名一致率 {gt_sum.at[0, 'rank_agreement']:.0%}"
                 "——右删失处理和净手续费口径是对的。"))
gt_sum'''),
code('''upsert_key_numbers(rows_from_specs(NB02_SPECS))
print(f"已写入 {len(NB02_SPECS)} 个关键数字 → {C.KEY_NUMBERS_PATH.relative_to(C.ROOT)}")'''),

md("## 5. 所以呢\n\n结论只依据 §1–§3 的业务数据分析；§4 的真值对照只用来评估方法本身。"),
code('''rows = [
    (f"{CHANNEL_CN[worst]} 90 天不回本，{CHANNEL_CN[best]}、KOL、应用商店回报约 2 倍",
     f"LTV90/CAC：{CHANNEL_CN[best]} {t.at[best, 'ltv_to_cac']:.2f}、KOL {t.at['kol', 'ltv_to_cac']:.2f}、"
     f"应用商店 {t.at['app_store_search', 'ltv_to_cac']:.2f}、{CHANNEL_CN[worst]} {t.at[worst, 'ltv_to_cac']:.2f}（只含看满 90 天的 cohort）",
     f"把{CHANNEL_CN[worst]}一半预算分批挪给邀请/KOL/应用商店，每批 +20%，看 30 天回报再加",
     f"每 30 天多 ${b.at[0.7, 'net_fee_90d_change_per_30d_budget_usd']:,.0f} 的 90 天净手续费（边际回报打 7 折的情景；"
     f"不打折 ${b.at[1.0, 'net_fee_90d_change_per_30d_budget_usd']:,.0f}）",
     f"边际回报未知（盈亏平衡折扣 {b.at[0.7, 'break_even_efficiency']:.0%}）；渠道容量有限；LTV 只含 90 天手续费"),
    ("空投最便宜，但用户质量最差",
     f"CAC ${t.at['airdrop_campaign', 'cac_per_registered_usd']:.2f}（最低）；D30 {t.at['airdrop_campaign', 'd30_retention']:.1%}；"
     f"快进快出 {q.at['airdrop_campaign', 'quick_cashout_share']:.1%}；第 8–29 天消失 {q.at['airdrop_campaign', 'gone_after_d7_share']:.1%}",
     "空投暂不加预算；奖励改为分期/延迟发放并加反女巫规则，渠道评估从「CAC 最低」改为「LTV/CAC + 质量信号」",
     "减少被薅羊毛的奖励支出，留下真实用户",
     "快进快出和一次性用户不等于女巫账户，需要设备/资金关联数据确认"),
    ("评估窗口太短会选错渠道",
     f"30 天窗口下所有渠道都未回本、排名也不同；90 天窗口下{CHANNEL_CN[best]}第一",
     "渠道 ROI 看板同时展示 30 天和 90 天，预算决策以看满 90 天的 cohort 为准",
     "避免误砍长期价值高的渠道",
     "90 天仍不是完整生命周期；新渠道需要先用 30 天信号做早期判断"),
]
display(Markdown(so_what_table(rows, "so_what_02_channel_quality.csv")))'''),
]
write(cells, "02_channel_quality.ipynb")
