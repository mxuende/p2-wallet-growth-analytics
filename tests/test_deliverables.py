"""交付物的测试：看板、Excel 增长模型、报告/README 的数字可追溯。

- 看板：dashboard/index.html 里内嵌的 JSON，KPI 值必须等于 key_numbers.csv；页面不能有任何外部请求；
- Excel：关键格子是公式；用 src/excel/formula_eval.py 按 Excel 的规则算【文件里真实的公式】，
  和 Python 参考模型（src/excel/models.py）比较；改输入格子后重算，证明"改了会自动重算"；
- 报告/README：由模板 + key_numbers 生成，手打的数字会被拦下。
"""
import io
import json
import math
import re

import openpyxl
import pytest

import config
from src.common.key_numbers import load_key_values
from src.excel.build_excel import EXCEL_PATH, build_workbook, workbook_bytes
from src.excel.formula_eval import WorkbookEvaluator
from src.excel.models import ltv_model, model_inputs, recall_tier

DASHBOARD = config.ROOT / "dashboard" / "index.html"
TOL = 1e-9


def close(a, b, tol=TOL):
    return abs(a - b) <= tol * max(1.0, abs(b))


@pytest.fixture(scope="module")
def values():
    return load_key_values()


# ============================== 看板 ==============================
def _dashboard_data():
    html = DASHBOARD.read_text(encoding="utf-8")
    m = re.search(r'<script id="dashboard-data" type="application/json">(.*?)</script>', html, flags=re.S)
    assert m, "看板里没有内嵌的 JSON 数据块"
    return html, json.loads(m.group(1))


def test_dashboard_embeds_data(values):
    _, data = _dashboard_data()
    kpis = data["kpis"]
    assert len(kpis) >= 6
    for card in kpis:                                   # 每张 KPI 卡的数值 = key_numbers.csv 的同名指标
        assert card["metric"] in values, card["metric"]
        assert card["value"] == values[card["metric"]], card["metric"]
    for name in ["kpi_watu_last_week", "kpi_registered_users", "kpi_d1_retention_all", "kpi_d30_retention_all"]:
        assert name in {c["metric"] for c in kpis}
    for section in ["weekly", "daily", "funnel", "retention", "channels", "monitor", "alerts", "experiment", "texts"]:
        assert data[section], section


def test_dashboard_chart_data_matches_key_numbers(values):
    _, data = _dashboard_data()
    for row in data["experiment"]:                      # 召回实验：每层提升和 CI = key_numbers
        t = row["tier"]
        assert row["uplift_pp"] == values[f"exp_uplift_{t}"]
        assert (row["ci_low_pp"], row["ci_high_pp"]) == (values[f"exp_uplift_{t}_ci_low"], values[f"exp_uplift_{t}_ci_high"])
    shorts = {"referral": "referral", "kol": "kol", "app_store_search": "app_store", "airdrop_campaign": "airdrop",
              "paid_social": "paid_social"}
    for row in data["channels"]:
        assert row["ltv_to_cac"] == pytest.approx(values[f"ltv90_cac_{shorts[row['channel']]}"], abs=1e-6)
    # 版本监控：Android / phone 的告警日正好是首次告警日到最后告警日（sql_10 的输出，04-08..04-18 那次事故）
    alerts = [r["date"] for r in data["monitor"] if r["segment"] == "Android / phone" and r["alert"]]
    assert alerts[0] == values["incident_detect_start"] and alerts[-1] == values["incident_detect_end"]
    assert len(alerts) == values["incident_alert_days"]


def test_dashboard_is_self_contained_and_honest():
    html, _ = _dashboard_data()
    assert '<meta charset="utf-8">' in html
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", html), "看板不能引用外部资源"
    assert "<link" not in html and not re.search(r"<script[^>]+src=", html)
    assert "fetch(" not in html and "XMLHttpRequest" not in html   # file:// 打开时不能读外部文件
    assert "模拟数据" in html and "Aurora Wallet" in html
    for caveat in ["推送 + 券", "CI 含 0", "长期价值", "真值"]:
        assert caveat in html, caveat


def test_dashboard_texts_are_traceable_and_file_is_current():
    from src.dashboard.build_dashboard import TEXTS, build_html
    from src.report.render_docs import render, untraced_numbers

    values = load_key_values()
    for key, template in TEXTS.items():
        assert untraced_numbers(render(template, values, mark=True, note=False)) == [], key
    assert DASHBOARD.read_text(encoding="utf-8") == build_html(), "看板过期了：请运行 python run_all.py"


# ============================== Excel：结构 ==============================
@pytest.fixture(scope="module")
def cells():
    return build_workbook()[1]


@pytest.fixture()
def wb():
    assert EXCEL_PATH.exists(), "先运行 python run_all.py 生成 Excel"
    return openpyxl.load_workbook(EXCEL_PATH)


def get(ev, cells, name):
    return ev.value(*cells[name])


def put(wb, cells, name, value):
    sheet, coord = cells[name]
    wb[sheet][coord] = value


def test_excel_has_required_sheets(wb):
    assert wb.sheetnames == ["使用说明", "渠道LTV回本", "召回ROI计算器", "交叉校验", "公式说明"]


KEY_FORMULAS = ["ltv90_paid_social", "ltv90_cac_paid_social", "ltv12_cac_kol", "payback_paid_social", "decay_kol",
                "incr_high", "coupon_mid", "cpr_high", "cpr_mid", "be_app_high", "roi_high", "plan_a_cpr",
                "plan_b_cost", "cac_app_store_ref", "crosscheck_overall"]


def test_excel_formulas(wb, cells, values):
    # 关键格子必须是公式（不是 Python 算好的数）；公式算出来的值 = Python 参考模型 = notebook 的分析结果
    for name in KEY_FORMULAS:
        sheet, coord = cells[name]
        value = wb[sheet][coord].value
        assert isinstance(value, str) and value.startswith("="), f"{name}（{sheet}!{coord}）不是公式：{value!r}"
    ev = WorkbookEvaluator(wb)
    assert get(ev, cells, "crosscheck_overall").startswith("全部一致")
    inputs = model_inputs(values)
    for ch, d in inputs["ltv"].items():
        m = ltv_model(d["cac"], d["ret"], d["fee"])
        assert close(get(ev, cells, f"ltv90_cac_{ch}"), m["ltv_obs_to_cac"])
        assert close(get(ev, cells, f"ltv12_cac_{ch}"), m["ltv_horizon_to_cac"])
        assert get(ev, cells, f"payback_{ch}") == m["payback_month"]
        assert get(ev, cells, f"ltv90_cac_{ch}") == pytest.approx(values[f"ltv90_cac_{d['short']}"], rel=1e-4)
    assert get(ev, cells, "cpr_high") == pytest.approx(values["exp_cost_per_incr_returner_high"], rel=1e-4)
    assert get(ev, cells, "cpr_mid") == pytest.approx(values["exp_cost_per_incr_returner_mid"], rel=1e-4)
    assert get(ev, cells, "plan_a_cpr") == pytest.approx(values["exp_launch_cost_per_returner_high_mid"], rel=1e-4)
    assert get(ev, cells, "sig_low").startswith("不显著")      # 低价值层提升 CI 含 0，表里必须标出来
    assert get(ev, cells, "sig_high").startswith("显著")


def test_excel_inputs_equal_key_numbers(wb, cells, values):
    # 黄色输入格 = key_numbers.csv 的数字（"唯一的数字来源"）
    for ch, short in [("paid_social", "paid_social"), ("kol", "kol"), ("app_store_search", "app_store")]:
        assert wb[cells[f"cac_{ch}"][0]][cells[f"cac_{ch}"][1]].value == values[f"cac_{short}"]
        for m in (1, 2, 3):
            assert wb["渠道LTV回本"][cells[f"ret_m{m}_{ch}"][1]].value == values[f"ltv_ret_m{m}_{short}"]
            assert wb["渠道LTV回本"][cells[f"fee_m{m}_{ch}"][1]].value == values[f"ltv_fee_active_m{m}_{short}"]
    for t in ("high", "mid", "low"):
        sheet = cells[f"uplift_{t}"][0]
        assert wb[sheet][cells[f"uplift_{t}"][1]].value == values[f"exp_uplift_{t}"]
        assert wb[sheet][cells[f"cost_per_target_{t}"][1]].value == values[f"exp_cost_per_treated_{t}"]
        assert wb[sheet][cells[f"n_{t}"][1]].value == (values[f"exp_tier_n_treatment_{t}"]
                                                         + values[f"exp_tier_n_control_{t}"])


def test_excel_recalculates_when_inputs_change(wb, cells):
    # 社媒投放：CAC 降到 5、第 2/3 月活跃率提高、手填月衰减 0.9 → 回本月份和 LTV/CAC 跟着变
    sheet = cells["cac_paid_social"][0]
    put(wb, cells, "cac_paid_social", 5.0)
    put(wb, cells, "ret_m2_paid_social", 0.5)
    put(wb, cells, "ret_m3_paid_social", 0.45)
    put(wb, cells, "decay_input_paid_social", 0.9)
    ret = [wb[sheet][cells[f"ret_m{m}_paid_social"][1]].value for m in (1, 2, 3)]
    fee = [wb[sheet][cells[f"fee_m{m}_paid_social"][1]].value for m in (1, 2, 3)]
    expected = ltv_model(5.0, ret, fee, decay=0.9)
    ev = WorkbookEvaluator(wb)
    assert close(get(ev, cells, "ltv12_cac_paid_social"), expected["ltv_horizon_to_cac"])
    assert get(ev, cells, "payback_paid_social") == expected["payback_month"]
    # 召回：高价值层目标人数改成 10,000、提升改成 8pp → 增量回流、每召回 1 人成本、和 CAC 的比较都重算
    put(wb, cells, "n_high", 10_000)
    put(wb, cells, "uplift_high", 8.0)
    rs = cells["n_high"][0]
    cost = wb[rs][cells["cost_per_target_high"][1]].value
    gross = wb[rs][cells["gross_per_target_high"][1]].value
    ev = WorkbookEvaluator(wb)
    cac_app = get(ev, cells, "cac_app_store_ref")
    exp = recall_tier(10_000, 8.0, cost, gross, cac_app, get(ev, cells, "cac_paid_social_ref"))
    assert exp["cost_per_returner"] < 5                    # 情景本身：提升 8pp 时高价值层每召回 1 人不到 5 USD
    assert close(get(ev, cells, "incr_high"), exp["incremental_returners"])
    assert close(get(ev, cells, "cpr_high"), exp["cost_per_returner"])
    assert close(get(ev, cells, "roi_high"), exp["roi"])
    social, cps = get(ev, cells, "cac_paid_social_ref"), exp["cost_per_returner"]
    label = ("低于应用商店 CAC" if cps <= cac_app else "介于应用商店和社媒 CAC 之间" if cps <= social else "高于社媒 CAC")
    assert get(ev, cells, "vs_cac_high") == label


def test_every_formula_cell_can_be_evaluated():
    wb = build_workbook()[0]
    ev, n = WorkbookEvaluator(wb), 0
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    value = ev.value(ws.title, c.coordinate)
                    assert value is not None and not (isinstance(value, float) and math.isnan(value)), \
                        f"{ws.title}!{c.coordinate}"
                    n += 1
    assert n > 250


def test_excel_build_is_deterministic_and_committed_file_is_current():
    first = workbook_bytes(build_workbook()[0])
    assert workbook_bytes(build_workbook()[0]) == first
    fresh, committed = openpyxl.load_workbook(io.BytesIO(first)), openpyxl.load_workbook(EXCEL_PATH)
    assert committed.sheetnames == fresh.sheetnames
    for ws in fresh.worksheets:
        old = committed[ws.title]
        for new_row, old_row in zip(ws.iter_rows(), old.iter_rows()):
            for a, b in zip(new_row, old_row):
                if isinstance(a.value, float):
                    assert math.isclose(a.value, b.value, rel_tol=1e-12, abs_tol=1e-15), a.coordinate
                else:
                    assert a.value == b.value, f"Excel 过期了（{ws.title}!{a.coordinate}）：请运行 python run_all.py"


# ============================== 报告 / README：数字可追溯 ==============================
def test_report_numbers_traceable():
    # 模板里的数字只能是 {指标名:格式} 占位符（从 key_numbers.csv 填入）；手打的数字只允许 allowed_literals() 里的口径参数
    from src.report.render_docs import DOCS, render, untraced_numbers

    values = load_key_values()
    for template, output in DOCS:
        marked = render(template.read_text(encoding="utf-8"), values, mark=True)
        assert untraced_numbers(marked) == [], f"{template.name} 里有不能追溯到 key_numbers 的数字"


def test_docs_are_rendered_from_key_numbers_and_up_to_date():
    from src.report.render_docs import DOCS, render

    values = load_key_values()
    for template, output in DOCS:
        assert output.exists(), f"缺少 {output.name}：请运行 python run_all.py"
        assert output.read_text(encoding="utf-8") == render(template.read_text(encoding="utf-8"), values), \
            f"{output.name} 过期了：请运行 python run_all.py"


def test_untraced_number_detector_catches_hand_typed_numbers():
    from src.report.render_docs import render, untraced_numbers

    marked = render("提升 {x:.2f}pp，D30 留存、14 天回流；手打的 9.18pp 不行", {"x": 5.31}, mark=True)
    assert untraced_numbers(marked) == ["9.18"]
