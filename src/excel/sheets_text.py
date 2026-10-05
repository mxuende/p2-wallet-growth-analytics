"""说明类工作表：使用说明、交叉校验、公式说明（教学）。

背景：
    - 使用说明：第一次打开文件的人 30 秒内知道"改哪里、看哪里、哪些数是假设"；
    - 交叉校验：Excel 公式结果、Python 参考模型结果、notebook 分析结果（key_numbers）三列并排，逐项显示是否一致；
    - 公式说明：每个公式的含义、Excel 写法、大白话——这是给零基础的自己看的教材。
"""
from src.excel import style as S
from src.excel.sheets_ltv import LTV
from src.excel.sheets_recall import RECALL

README, CHECK, TEACH = "使用说明", "交叉校验", "公式说明"


def _ref(cells, name):
    sheet, coord = cells[name]
    return f"'{sheet}'!{coord}"


def add_readme(wb):
    ws = wb.active
    ws.title = README
    S.title(ws, "Aurora Wallet 增长模型（模拟数据 · 教学用）",
            "Aurora Wallet 是虚构产品；本文件里的成本、留存、实验结果全部来自模拟数据（src/simulate/），"
            "不是任何真实公司的业务数据。")
    lines = [
        ("怎么用", "只改黄色格子，白色格子是公式，会自动重算（Excel、WPS、LibreOffice 都可以）。"),
        ("颜色", "黄色 = 输入；白色 = 公式（不要手改）；浅蓝 = 表头；红字 = 必须知道的假设和局限；校验格通过变绿、不通过变红。"),
        (LTV, "每个渠道：CAC、前 3 个月活跃率、每个活跃用户每月净手续费 → 累计 LTV、LTV90/CAC、12 个月 LTV/CAC、第几个月回本。"
              "前 3 个月是实测，第 4 个月起是外推假设（衰减系数可改）。"),
        (RECALL, "召回活动：每层目标人数 × 回流提升 → 增量回流人数；券成本 ÷ 增量回流 → 每多召回 1 人的成本，"
                 "和新用户 CAC 比较；方案 A（只发高/中层）vs 方案 B（三层全发）。"),
        ("最重要的三条局限", "① 召回的提升来自「推送 + 券」组合，不能全部归给券；② 收入端是点估计、95% CI 含 0，"
                       "不能据此说券赚钱；③ 回本月份超过 3 个月的部分依赖外推假设。"),
        (CHECK, "Excel 公式结果 vs Python 参考模型（src/excel/models.py）vs notebook 的分析结果（key_numbers.csv），逐项比较。"),
        (TEACH, "每个公式的数学含义、Excel 写法、大白话——先看这一页再看计算器。"),
        ("默认值从哪来", "黄色格子的默认值全部来自 outputs/tables/key_numbers.csv（报告、README、看板用的也是这张表），"
                     "所以四处的数字一致。"),
        ("兼容性", "只用 SUM / SUMPRODUCT / IF / MIN / MAX / ABS / AND 和四则运算、乘方，"
                 "Excel 2007 及以上、WPS、LibreOffice 都能打开并自动重算。"),
        ("怎么生成", "由 python run_all.py（src/excel/build_excel.py）生成。手工改过的文件下次运行会被覆盖，想保留请另存一份。"),
    ]
    for r, (k, v) in enumerate(lines, start=4):
        ws[f"A{r}"], ws[f"B{r}"] = k, v
        ws[f"A{r}"].font = S.Font(bold=True)
        ws[f"B{r}"].alignment = S.WRAP
        ws.row_dimensions[r].height = 32
    S.widths(ws, {"A": 18, "B": 110})


def add_crosscheck(wb, cells, checks, tolerance, key_tolerance):
    """checks：[(检查项, key_numbers 指标名或空, 格子名称, Python 值, key_numbers 值或 None), ...]。"""
    ws = wb.create_sheet(CHECK)
    S.title(ws, "交叉校验：Excel 公式 vs Python 参考模型 vs notebook 分析结果",
            "Python 和 key_numbers 两列是生成本文件时写入的固定值。改了黄色输入后 Excel 列会变、另外两列不会——"
            "这时出现「不一致」是正常的（你在做假设分析）；恢复默认输入或重新运行 python run_all.py 即可。")
    ws["A3"], ws["C3"] = "Excel vs Python 允许的相对误差", "Excel vs key_numbers 允许的相对误差（输入只保留 6 位小数）"
    S.put(ws, "B3", tolerance, "0.0E+00")
    S.put(ws, "D3", key_tolerance, "0.0E+00")
    first, last = 7, 7 + len(checks) - 1
    ws["A4"] = "总体结论"
    S.put(ws, "B4", f'=IF(SUM(I{first}:I{last})=0,"全部一致：Excel 公式与 Python、分析结果相同","有不一致的项，见下表")')
    S.check_colors(ws, "B4", ok_words=("全部",))
    S.header(ws, 6, ["检查项", "key_numbers 指标", "Excel 公式结果", "Python 参考模型\n（同样输入）",
                     "notebook 分析结果\n（key_numbers）", "Excel vs Python", "Excel vs 分析结果", "", "不一致 = 1"])
    for r, (label, metric, cell_name, python_value, key_value) in enumerate(checks, start=first):
        ws[f"A{r}"], ws[f"B{r}"] = label, metric
        S.put(ws, f"C{r}", f"={_ref(cells, cell_name)}", S.NUM)
        S.put(ws, f"D{r}", python_value, S.NUM)
        S.put(ws, f"E{r}", key_value, S.NUM)
        S.put(ws, f"F{r}", f'=IF(ABS(C{r}-D{r})<=$B$3*MAX(1,ABS(D{r})),"一致","不一致")')
        S.put(ws, f"G{r}", f'=IF(E{r}="","（无对应指标）",IF(ABS(C{r}-E{r})<=$D$3*MAX(1,ABS(E{r})),"一致","不一致"))')
        S.put(ws, f"I{r}", f'=IF(AND(F{r}="一致",G{r}<>"不一致"),0,1)')
    S.check_colors(ws, f"F{first}:G{last}", ok_words=("一致", "（无"))
    cells["crosscheck_overall"] = (CHECK, "B4")
    cells["crosscheck_rows"] = (CHECK, f"A{first}:G{last}")
    S.widths(ws, {"A": 44, "B": 40, "C": 16, "D": 18, "E": 18, "F": 14, "G": 16, "H": 2, "I": 10})
    ws.row_dimensions[6].height = 32


def add_teaching(wb, cells):
    ws = wb.create_sheet(TEACH)
    S.title(ws, "公式说明：每个数字是怎么算出来的", "最后一列是当前的值（以「社媒投放」和「高价值层」为例，引用计算器，自动更新）。")
    S.header(ws, 4, ["概念", "数学公式", "Excel 写法（在格子里输入时前面加等号）", "大白话", "现在的值"])
    rows = [
        ("CAC（获客成本）", "CAC = 渠道买量总成本 ÷ 完成注册人数", "输入（来自 notebook 02）",
         "拉来一个注册用户花多少钱。分母用「完成注册」而不是「开始注册」，否则会低估 CAC。", "cac_paid_social"),
        ("第 m 个月活跃率", "r_m = 第 m 个月打开过 App 的人 ÷ 注册人数", "前 3 个月输入；之后 第3月×衰减^(m−3)",
         "每个月还有多少人在用。第 1 个月包含注册当天，所以接近 100%。", "ret_m2_paid_social"),
        ("月衰减（外推假设）", "d = r_3 ÷ r_2（可手填覆盖）", "IF(手填=\"\", 第3月/第2月, 手填)",
         "从第 4 个月起，每个月的活跃率是上个月的 d 倍。它只是情景假设：真实留存曲线通常越往后越平。", "decay_paid_social"),
        ("累计 LTV", "LTV_M = Σ(m=1..M) r_m × f_m", "上个月累计 + 本月活跃率 × 本月每活跃用户净手续费",
         "平均每个注册用户到第 M 个月为止贡献了多少净手续费（扣掉券）。", "ltv90_paid_social"),
        ("LTV90 / CAC", "前 3 个月累计 LTV ÷ CAC", "LTV90/CAC",
         "每花 1 美元买量，90 天收回多少。< 1 表示 90 天内没回本。和 notebook 02 的数字相同（见交叉校验页）。",
         "ltv90_cac_paid_social"),
        ("回本月份", "最小的 M，使 LTV_M ≥ CAC", "IF(LTV_M>=CAC, M, 99) 再取 MIN",
         "辅助行把「已回本」的月份记成月份号、没回本记 99，取最小值就是第一次回本的月份。超过 3 个月 = 依赖外推。",
         "payback_paid_social"),
        ("增量回流人数", "N × 提升（pp）÷ 100", "目标人数*提升/100",
         "因为发券（+推送）而多回来的人数。提升来自随机实验，所以是因果的「增量」，不是「回来的总人数」。", "incr_high"),
        ("每多召回 1 人的券成本", "券成本合计 ÷ 增量回流人数", "IF(增量>0, 券成本/增量, \"算不出\")",
         "注意分母是「增量」：本来就会自己回来的人不算在内，所以比「券成本 ÷ 回来的人」高得多。", "cpr_high"),
        ("打平 CAC 所需提升", "人均券成本 ÷ CAC × 100（pp）", "人均券成本/CAC*100",
         "提升至少要多大，每召回 1 人的券钱才不超过拉 1 个新用户的钱（只比成本，不比长期价值）。", "be_app_high"),
        ("14 天 ROI（点估计）", "(增量毛手续费 − 券成本) ÷ 券成本", "IF(券成本>0, 净/券成本, \"—\")",
         "演示怎么算。实验里收入端的 95% CI 含 0，所以不能拿这个数说「券赚钱」。", "roi_high"),
        ("函数兼容性", "—", "SUMPRODUCT / IF / MIN",
         "只用老函数（不用 XLOOKUP、LET、动态数组），Excel 2007+、WPS、LibreOffice 都能算。", None),
    ]
    for r, (concept, math_text, excel_text, plain, cell_name) in enumerate(rows, start=5):
        ws[f"A{r}"], ws[f"B{r}"], ws[f"C{r}"], ws[f"D{r}"] = concept, math_text, excel_text, plain
        if cell_name:
            S.put(ws, f"E{r}", f"={_ref(cells, cell_name)}", S.NUM)
        for col in "ABCD":
            ws[f"{col}{r}"].alignment = S.WRAP
        ws.row_dimensions[r].height = 48
    S.widths(ws, {"A": 22, "B": 34, "C": 34, "D": 62, "E": 16})
