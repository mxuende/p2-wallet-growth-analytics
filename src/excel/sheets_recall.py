"""工作表「召回ROI计算器」：下一波召回发给谁、能多召回多少人、每多召回 1 人花多少券钱、和拉新 CAC 比贵不贵。

背景：
    运营要决定"下一波推送 + 手续费减免券发给哪几层用户"。召回实验（notebook 05）给出了每层的回流提升和券成本；
    这里把它做成计算器：改目标人数、提升、人均券成本，马上看到增量回流人数、券成本、每多召回 1 人的成本，
    以及它和新用户获客成本（CAC，自动引用「渠道LTV回本」页）的比较。

必须写在表里的注意事项（容易被忽略）：
    - 处理是"推送 + 券"的捆绑，没有只推送组：提升不能全部归给券；
    - 每多召回 1 人的成本只算券钱（不含推送和运营人力）；回流者的长期价值没有验证，不能和新注册用户的 CAC 直接划等号；
    - 收入端（14 天增量手续费）是点估计，95% CI 含 0：计算器里的 ROI 只演示怎么算，不能据此说券赚钱；
    - 低价值层的提升不显著（CI 含 0），它的"每召回 1 人成本"不可信。
"""
from src.analysis.deliverable_specs import TIERS
from src.excel import style as S
from src.excel.models import PLANS
from src.excel.sheets_ltv import LTV

RECALL = "召回ROI计算器"
FIRST = 6


def _register(cells, **names):
    for name, coord in names.items():
        cells[name] = (RECALL, coord)


def add_recall_sheet(wb, cells, inputs, values):
    ws = wb.create_sheet(RECALL)
    n = len(TIERS)
    last = FIRST + n - 1
    S.title(ws, "召回活动 ROI 计算器：推送 + 跨链手续费减免券（Aurora Wallet · 模拟数据）",
            "黄色 = 输入（默认值 = 召回实验的点估计，来自 key_numbers.csv）；白色 = 公式。"
            "默认目标人数 = 本次实验该层的实验组 + 对照组人数（同等规模的一波）。")
    ws["A3"] = ("注意：提升来自「推送 + 券」的组合（没有只推送组）；成本只算券钱；收入端是点估计且 95% CI 含 0——"
                "本页的 ROI 只演示算法，不能据此说券赚钱。")
    ws["A3"].font = S.Font(color="9C0006")
    S.section(ws, 4, "输入（黄色格子可以改）")
    S.header(ws, 5, ["价值层", "每波目标用户数", "14 天回流提升\n（pp）", "提升 95% CI\n下限（pp）", "提升 95% CI\n上限（pp）",
                     "人均券成本\n（USD/目标用户，按实际抵扣）", "人均增量毛手续费\n（USD/目标用户，14 天）",
                     "方案 A 发券？\n（1 = 发，0 = 不发）", "方案 B 发券？\n（1 = 发，0 = 不发）", "层代码"])
    for i, (t, cn) in enumerate(TIERS):
        r, v = FIRST + i, inputs["recall"][t]
        ws[f"A{r}"], ws[f"J{r}"] = cn, t
        S.put(ws, f"B{r}", v["n"], S.COUNT, is_input=True)
        S.put(ws, f"C{r}", v["uplift_pp"], "0.00", is_input=True)
        S.put(ws, f"D{r}", values[f"exp_uplift_{t}_ci_low"], "0.00", is_input=True)
        S.put(ws, f"E{r}", values[f"exp_uplift_{t}_ci_high"], "0.00", is_input=True)
        S.put(ws, f"F{r}", v["cost_per_target"], S.USD4, is_input=True)
        S.put(ws, f"G{r}", v["gross_per_target"], S.USD4, is_input=True)
        S.put(ws, f"H{r}", PLANS["A"][t], "0", is_input=True)
        S.put(ws, f"I{r}", PLANS["B"][t], "0", is_input=True)
        _register(cells, **{f"n_{t}": f"B{r}", f"uplift_{t}": f"C{r}", f"cost_per_target_{t}": f"F{r}",
                            f"gross_per_target_{t}": f"G{r}", f"plan_a_{t}": f"H{r}", f"plan_b_{t}": f"I{r}"})

    S.section(ws, 10, "对比基准：新用户的获客成本（自动引用「渠道LTV回本」页，那边改了这里跟着变）")
    ws["A11"], ws["A12"] = "应用商店搜索 CAC（USD/注册用户）", "社媒投放 CAC（USD/注册用户）"
    S.put(ws, "B11", f"='{LTV}'!{cells['cac_app_store_search'][1]}", S.USD)
    S.put(ws, "B12", f"='{LTV}'!{cells['cac_paid_social'][1]}", S.USD)
    _register(cells, cac_app_store_ref="B11", cac_paid_social_ref="B12")

    S.section(ws, 14, "每层结果（公式）")
    S.header(ws, 15, ["价值层", "增量回流人数", "券成本合计\n（USD）", "每多召回 1 人\n的券成本（USD）", "和 CAC 比",
                      "提升是否显著", "打平应用商店 CAC\n所需提升（pp）", "打平社媒 CAC\n所需提升（pp）",
                      "14 天增量净手续费\n（已扣券，USD）", "14 天 ROI\n（点估计，CI 含 0）"])
    for i, (t, cn) in enumerate(TIERS):
        r, src = 16 + i, FIRST + i
        ws[f"A{r}"] = f"=A{src}"
        S.put(ws, f"B{r}", f"=B{src}*C{src}/100", "#,##0.0")
        S.put(ws, f"C{r}", f"=B{src}*F{src}", S.USD)
        S.put(ws, f"D{r}", f'=IF(B{r}>0,C{r}/B{r},"提升 ≤ 0，算不出")', S.USD)
        S.put(ws, f"E{r}", f'=IF(B{r}<=0,"—",IF(D{r}<=$B$11,"低于应用商店 CAC",'
                           f'IF(D{r}<=$B$12,"介于应用商店和社媒 CAC 之间","高于社媒 CAC")))')
        S.put(ws, f"F{r}", f'=IF(D{src}>0,"显著：CI 不含 0","不显著：CI 含 0，成本数字不可信")')
        S.put(ws, f"G{r}", f"=F{src}/$B$11*100", "0.00")
        S.put(ws, f"H{r}", f"=F{src}/$B$12*100", "0.00")
        S.put(ws, f"I{r}", f"=B{src}*G{src}-C{r}", S.USD)
        S.put(ws, f"J{r}", f'=IF(C{r}>0,I{r}/C{r},"—")', S.PCT1)
        _register(cells, **{f"incr_{t}": f"B{r}", f"coupon_{t}": f"C{r}", f"cpr_{t}": f"D{r}",
                            f"vs_cac_{t}": f"E{r}", f"sig_{t}": f"F{r}", f"be_app_{t}": f"G{r}",
                            f"be_social_{t}": f"H{r}", f"net_fee_{t}": f"I{r}", f"roi_{t}": f"J{r}"})
    S.check_colors(ws, "F16:F18", ok_words=("显著",))

    S.section(ws, 20, "方案汇总（方案 A：只发高/中价值层 = notebook 05 的建议；方案 B：三层全发）")
    S.header(ws, 21, ["方案", "覆盖目标用户", "增量回流人数", "券成本合计（USD）", "每多召回 1 人\n的券成本（USD）",
                      "14 天增量净手续费\n（点估计，CI 含 0）"])
    first_res, last_res = 16, 16 + n - 1
    for r, (name, flag) in zip((22, 23), (("方案 A", "H"), ("方案 B", "I"))):
        f_rng = f"{flag}{FIRST}:{flag}{last}"
        ws[f"A{r}"] = name
        S.put(ws, f"B{r}", f"=SUMPRODUCT({f_rng},B{FIRST}:B{last})", S.COUNT)
        S.put(ws, f"C{r}", f"=SUMPRODUCT({f_rng},B{first_res}:B{last_res})", "#,##0.0")
        S.put(ws, f"D{r}", f"=SUMPRODUCT({f_rng},C{first_res}:C{last_res})", S.USD)
        S.put(ws, f"E{r}", f'=IF(C{r}>0,D{r}/C{r},"—")', S.USD)
        S.put(ws, f"F{r}", f"=SUMPRODUCT({f_rng},I{first_res}:I{last_res})", S.USD)
        tag = name[-1].lower()
        _register(cells, **{f"plan_{tag}_users": f"B{r}", f"plan_{tag}_incr": f"C{r}", f"plan_{tag}_cost": f"D{r}",
                            f"plan_{tag}_cpr": f"E{r}", f"plan_{tag}_net_fee": f"F{r}"})

    S.section(ws, 25, "怎么读（结论以 holdout 读数为准，不以本页 ROI 为准）")
    notes = [
        f"中价值层每多召回 1 人约 {values['exp_cost_per_incr_returner_mid']:.2f} USD，远低于付费渠道的 CAC；"
        f"高价值层约 {values['exp_cost_per_incr_returner_high']:.2f} USD，介于应用商店"
        f"（{values['cac_app_store']:.2f}）和社媒投放（{values['cac_paid_social']:.2f}）CAC 之间。",
        "这只说明「召回一个人的券钱比拉一个新用户便宜」；回流者能留多久、贡献多少，还没有验证，不能和新用户 CAC 直接划等号。",
        f"收入端：高价值层 14 天人均增量净手续费 95% CI 为 {values['exp_incr_net_fee_high_ci_low']:.2f} ~ "
        f"{values['exp_incr_net_fee_high_ci_high']:.2f} USD（含 0），所以不能说券赚钱。",
        f"把拉新预算挪给召回之前，先每波留 10% 长期对照组（holdout）；按现在的方差约需累计 "
        f"{values['exp_holdout_waves_needed_10pct']} 波才能读出收入差。",
        "提升来自「推送 + 券」的组合：下一波加一个「只推送」组，才能把券本身的贡献拆出来。",
    ]
    for k, text in enumerate(notes, start=26):
        ws[f"A{k}"] = f"{k - 25}. {text}"
        ws.merge_cells(f"A{k}:J{k}")
        ws[f"A{k}"].alignment = S.WRAP
        ws.row_dimensions[k].height = 30
    S.widths(ws, {"A": 34, "B": 15, "C": 15, "D": 16, "E": 24, "F": 26, "G": 20, "H": 18, "I": 18, "J": 12})
    for r in (5, 15, 21):
        ws.row_dimensions[r].height = 46
    ws.freeze_panes = "B6"
