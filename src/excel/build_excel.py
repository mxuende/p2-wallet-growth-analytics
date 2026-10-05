"""生成 excel/增长模型.xlsx，并把"Excel 公式 vs Python vs 分析结果"的交叉校验和模型结果写进 key_numbers。

背景：
    市场和运营不写 Python，他们要的是一个能自己改 CAC、留存、目标人数，马上看到回本月份和召回成本的 Excel。
    本文件用 openpyxl 写出【真实公式】的工作簿，再用 formula_eval.py 把这些公式算一遍，做两层核对：
      1. Excel 公式 vs Python 参考模型（src/excel/models.py，同样的输入）：相对误差 ≤ 1e-9；
      2. Excel 公式 vs notebook 的分析结果（key_numbers.csv，例如 LTV90/CAC、每多召回 1 人成本）：
         输入只保留了 6 位小数，所以允许相对误差 ≤ 1e-4。
    任何一项不一致 → 直接报错，不写文件（不能交付一个算错的模型）。

用法：python -m src.excel.build_excel（run_all.py 会调用 build_excel()）。
"""
import io
import zipfile

import openpyxl
import pandas as pd

import config
from src.analysis.deliverable_specs import EXCEL_SPECS, TIERS
from src.common.key_numbers import load_key_values, rows_from_specs, upsert_key_numbers
from src.excel import sheets_ltv, sheets_recall, sheets_text
from src.excel.formula_eval import WorkbookEvaluator
from src.excel.models import ltv_model, model_inputs, recall_model

EXCEL_PATH = config.ROOT / "excel" / "增长模型.xlsx"
TOLERANCE = 1e-9                                   # Excel vs Python（同样输入）的相对误差
KEY_TOLERANCE = 1e-4                               # Excel vs key_numbers（输入四舍五入到 6 位小数）
FIXED_TIME = (2026, 1, 1, 0, 0, 0)                 # 固定文件时间戳：同样的输入 → 逐字节相同的文件
CHECK_CSV = config.TABLES_DIR / "excel_crosscheck.csv"
SUMMARY_CSV = config.TABLES_DIR / "excel_crosscheck_summary.csv"
LTV_SUMMARY_CSV = config.TABLES_DIR / "excel_ltv_summary.csv"


def python_checks(inputs, values):
    """[(检查项, key_numbers 指标名或空, Excel 格子名称, Python 值, key_numbers 值或 None), ...]。"""
    checks = []
    for ch, d in inputs["ltv"].items():
        m, short, cn = ltv_model(d["cac"], d["ret"], d["fee"]), d["short"], d["cn"]
        checks += [
            (f"{cn}：LTV90（USD/注册用户）", f"ltv90_{short}", f"ltv90_{ch}", m["ltv_obs"]),
            (f"{cn}：LTV90 / CAC", f"ltv90_cac_{short}", f"ltv90_cac_{ch}", m["ltv_obs_to_cac"]),
            (f"{cn}：月衰减（外推假设）", "", f"decay_{ch}", m["decay"]),
            (f"{cn}：12 个月 LTV / CAC（外推）", "", f"ltv12_cac_{ch}", m["ltv_horizon_to_cac"]),
        ]
        if isinstance(m["payback_month"], int):
            checks.append((f"{cn}：回本月份", "", f"payback_{ch}", m["payback_month"]))
    tiers, plans = recall_model(inputs)
    for t, cn in TIERS:
        r = tiers[t]
        checks += [
            (f"{cn}层：增量回流人数", "", f"incr_{t}", r["incremental_returners"]),
            (f"{cn}层：打平应用商店 CAC 所需提升（pp）", f"exp_breakeven_uplift_vs_app_store_{t}", f"be_app_{t}",
             r["breakeven_uplift_vs_app_store_pp"]),
            (f"{cn}层：打平社媒 CAC 所需提升（pp）", f"exp_breakeven_uplift_vs_paid_social_{t}", f"be_social_{t}",
             r["breakeven_uplift_vs_paid_social_pp"]),
            (f"{cn}层：14 天 ROI（点估计）", f"exp_roi_{t}", f"roi_{t}", r["roi"]),
        ]
        if t != "low":                                  # 低价值层提升不显著，专题分析没有登记它的"每召回 1 人成本"
            checks.append((f"{cn}层：每多召回 1 人的券成本", f"exp_cost_per_incr_returner_{t}", f"cpr_{t}",
                           r["cost_per_returner"]))
    checks += [
        ("方案 A（高/中层）：增量回流人数", "exp_launch_returners_high_mid", "plan_a_incr", plans["A"]["incremental_returners"]),
        ("方案 A（高/中层）：券成本合计", "exp_launch_cost_high_mid", "plan_a_cost", plans["A"]["coupon_cost"]),
        ("方案 A（高/中层）：每多召回 1 人的券成本", "exp_launch_cost_per_returner_high_mid", "plan_a_cpr",
         plans["A"]["cost_per_returner"]),
        ("方案 B（三层全发）：券成本合计", "exp_launch_cost_all", "plan_b_cost", plans["B"]["coupon_cost"]),
        ("方案 B（三层全发）：每多召回 1 人的券成本", "exp_launch_cost_per_returner_all", "plan_b_cpr",
         plans["B"]["cost_per_returner"]),
    ]
    return [(label, metric, cell, float(py), float(values[metric]) if metric else None)
            for label, metric, cell, py in checks]


def build_workbook(values=None):
    """生成工作簿（不写文件）。返回 (workbook, cells, checks)；cells = {格子名称: (工作表, 坐标)}。"""
    values = values or load_key_values()
    inputs = model_inputs(values)
    wb, cells = openpyxl.Workbook(), {}
    sheets_text.add_readme(wb)
    sheets_ltv.add_ltv_sheet(wb, cells, inputs)
    sheets_recall.add_recall_sheet(wb, cells, inputs, values)
    checks = python_checks(inputs, values)
    sheets_text.add_crosscheck(wb, cells, checks, TOLERANCE, KEY_TOLERANCE)
    sheets_text.add_teaching(wb, cells)
    for ws in wb.worksheets:                         # 打印时横向、宽度缩放到一页
        ws.page_setup.orientation = "landscape"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    wb.properties.creator = "Aurora Wallet 作品集（模拟数据）"
    wb.properties.created = wb.properties.modified = pd.Timestamp("2026-01-01").to_pydatetime()
    return wb, cells, checks


def workbook_bytes(wb):
    """把工作簿存成字节串。openpyxl 会写入"当前时间"，这里统一改成固定时间，保证重复运行文件不变。"""
    raw = io.BytesIO()
    wb.save(raw)
    out = io.BytesIO()
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "docProps/core.xml":
                text = data.decode("utf-8")
                start = text.index("<dcterms:modified")
                end = text.index("</dcterms:modified>")
                head = text[start:text.index(">", start) + 1]
                data = (text[:start] + head + "2026-01-01T00:00:00Z" + text[end:]).encode("utf-8")
            info = zipfile.ZipInfo(item.filename, date_time=FIXED_TIME)
            info.compress_type, info.external_attr, info.create_system = zipfile.ZIP_DEFLATED, 0o600 << 16, 0
            dst.writestr(info, data)
    return out.getvalue()


def crosscheck_table(wb, cells):
    """用公式求值器把交叉校验页算一遍：每一项 Excel 值、Python 值、key_numbers 值、是否一致。"""
    ev = WorkbookEvaluator(wb)
    sheet, ref = cells["crosscheck_rows"]
    first, last = (int(x[1:]) for x in ref.split(":"))
    rows = []
    for r in range(first, last + 1):
        key = ev.value(sheet, f"E{r}")
        rows.append({"check": ev.value(sheet, f"A{r}"), "metric": ev.value(sheet, f"B{r}") or "",
                     "excel_value": round(ev.value(sheet, f"C{r}"), 9),
                     "python_value": round(ev.value(sheet, f"D{r}"), 9),
                     "key_numbers_value": "" if key is None else key,
                     "excel_vs_python": ev.value(sheet, f"F{r}"), "excel_vs_key_numbers": ev.value(sheet, f"G{r}")})
    return pd.DataFrame(rows), ev.value(*cells["crosscheck_overall"])


def ltv_summary(inputs):
    """回本模型的结果（与 Excel 公式一致，交叉校验已核对），写进 key_numbers 给报告引用。"""
    rows = []
    for ch, d in inputs["ltv"].items():
        m = ltv_model(d["cac"], d["ret"], d["fee"])
        rows.append({"channel": ch, "cac_usd": d["cac"], "monthly_decay": m["decay"], "ltv90_usd": m["ltv_obs"],
                     "ltv90_to_cac": m["ltv_obs_to_cac"], "ltv12_usd": m["ltv_horizon"],
                     "ltv12_to_cac": m["ltv_horizon_to_cac"], "payback_month": m["payback_month"]})
    table = pd.DataFrame(rows)
    num = table.select_dtypes("float").columns
    table[num] = table[num].round(6)
    return table


def build_excel(path=EXCEL_PATH):
    """写出 Excel + 交叉校验表，并把结果登记到 key_numbers.csv。任何一项不一致就报错。"""
    values = load_key_values()
    wb, cells, _ = build_workbook(values)
    table, overall = crosscheck_table(wb, cells)
    bad = table[(table["excel_vs_python"] != "一致") | (table["excel_vs_key_numbers"] == "不一致")]
    if len(bad) or not str(overall).startswith("全部一致"):
        raise AssertionError(f"Excel 公式与 Python / 分析结果不一致：\n{bad}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(workbook_bytes(wb))
    table.to_csv(CHECK_CSV, index=False, encoding="utf-8", lineterminator="\n")
    summary = pd.DataFrame([
        {"metric": "n_checks", "value": len(table), "note": "交叉校验页的检查项数"},
        {"metric": "n_consistent", "value": int((table["excel_vs_python"] == "一致").sum()),
         "note": "Excel 公式结果 = Python 参考模型结果的项数"},
        {"metric": "n_linked", "value": int((table["metric"] != "").sum()),
         "note": "其中能对上 notebook 分析结果（key_numbers）的项数"},
    ], dtype=object)
    summary.to_csv(SUMMARY_CSV, index=False, encoding="utf-8", lineterminator="\n")
    ltv_summary(model_inputs(values)).to_csv(LTV_SUMMARY_CSV, index=False, encoding="utf-8", lineterminator="\n")
    upsert_key_numbers(rows_from_specs(EXCEL_SPECS))
    return {"path": path, "n_checks": len(table), "n_consistent": int((table["excel_vs_python"] == "一致").sum()),
            "n_linked": int((table["metric"] != "").sum()), "overall": overall}


if __name__ == "__main__":
    result = build_excel()
    print(f"已生成 {result['path'].name}：{result['n_consistent']}/{result['n_checks']} 项与 Python 一致，"
          f"{result['n_linked']} 项对上了 notebook 的分析结果")
