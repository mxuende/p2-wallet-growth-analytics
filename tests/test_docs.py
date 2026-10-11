"""报告、README、run_all 的"质量门槛"测试：结构、措辞、注意事项、可复现、Windows 友好。

- 报告必须先给结论，包含规定的专题；每个专题都按"发现 → 证据 → 建议 → 预期影响 → 局限"写，并嵌入图；
- 有"与真值对照"一节，真值数字只出现在标了"真值"的地方；召回不能写成"券能赚钱"；
- 公开仓库不能出现禁用词（词表见下方 BANNED；扫描 README、报告、看板、docs、代码、notebook、Excel）；
- run_all.py 要能被 import、按 01 → 05 顺序执行 notebook、不记录运行时间，代码不写死本机路径。
"""
import base64
import json
import re

import openpyxl
import pytest

import config
from src.common.key_numbers import load_key_values

ROOT = config.ROOT
REPORT = ROOT / "report" / "钱包增长专题分析报告.md"
README = ROOT / "README.md"
README_EN = ROOT / "README_EN.md"
DASHBOARD = ROOT / "dashboard" / "index.html"
EXCEL = ROOT / "excel" / "增长模型.xlsx"
TOPICS = ["留存下降排查", "市场冲击还是产品问题", "渠道质量与预算重分配", "流失预警与召回 ROI", "激活关键行为"]
SO_WHAT = ["先看结果", "依据", "我的建议", "预计效果", "需要注意"]
# 禁用词表用 base64 编码保存，避免本测试文件自己出现这些词；解码后逐词扫描，不区分大小写
_BANNED_B64 = (
    "6LWMCuWNmuW9qQpjYXNpbm8KZ2FtYmwKYmFjY2FyYXQK55m+5a625LmQCui9ruebmApyb3VsZXR0ZQrluoTlrrYKaG91c2UgZWRnZQpob3VzZWVkZ2UK5LiL5rOoCuW9qeelqArogIHomY7mnLoK55yf5Lq66KeG6K6v"
)
BANNED = base64.b64decode(_BANNED_B64).decode("utf-8").split("\n")


def _report():
    return REPORT.read_text(encoding="utf-8")


def _readme():
    return README.read_text(encoding="utf-8")


def _sections(text):
    """{二级标题: 正文}。"""
    parts = re.split(r"^## ", text, flags=re.M)[1:]
    return {p.split("\n", 1)[0].strip(): p for p in parts}


def _find(sections, name):
    return next(body for head, body in sections.items() if name in head)


def test_report_puts_conclusions_first_and_has_required_topics():
    heads = list(_sections(_report()))
    assert "结论" in heads[0], heads[:2]
    positions = [next(i for i, h in enumerate(heads) if t in h) for t in TOPICS + ["与真值对照", "局限"]]
    assert positions == sorted(positions), "章节顺序不对"


def test_each_topic_answers_so_what_and_embeds_figures():
    sections = _sections(_report())
    for name in TOPICS:
        body = _find(sections, name)
        idx = [body.find(label) for label in SO_WHAT]
        assert -1 not in idx, f"「{name}」缺少 {SO_WHAT[idx.index(-1)]}"
        assert idx == sorted(idx), f"「{name}」没有按 发现→证据→建议→预期影响→局限 的顺序"
        assert re.search(r"!\[[^\]]*\]\(", body), f"「{name}」没有嵌入图"


def test_docs_reference_existing_figures():
    text = _report()
    for link in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text):
        assert (REPORT.parent / link).resolve().exists(), link
    for fig in config.FIGURES_DIR.glob("*.png"):          # 每张图都在报告里用到
        assert fig.name in text, fig.name
    readme_visible = re.sub(r"<!--.*?-->", "", _readme(), flags=re.S)
    readme_figs = [link for link in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", readme_visible)
                   if not link.startswith("http")]                      # 外链的 CI 徽章不算仓库里的图
    assert 3 <= len(readme_figs) <= 5      # 含看板截图
    assert all((ROOT / f).exists() for f in readme_figs)


def test_report_separates_ground_truth_from_findings():
    text, values = _report(), load_key_values()
    truth = _find(_sections(text), "与真值对照")
    assert "标准答案" in truth and "分析时没有读" in truth
    # 激活的真实因果效应只能出现在标了"真值"的行；观察性估计必须标明不是因果
    gt1 = f"{values['gt1_true_causal_att_pp']:.2f}"
    for line in text.splitlines():
        if gt1 in line:
            assert "真值" in line, line
        if f"{values['aha_adjusted_att_pp']:.1f}pp" in line:
            assert re.search("观察|不是因果|不能当成因果|相关", line), line


def test_report_carries_caveats_and_does_not_claim_coupons_are_profitable():
    text = _report()
    for phrase in ["模拟", "推送 + 券", "CI 含 0", "非实测", "长期价值", "holdout", "相关不等于因果", "外推"]:
        assert phrase in text, phrase
    for m in re.finditer("赚钱", text):                  # 每次提到"赚钱"都必须是否定的说法
        assert "不" in text[max(0, m.start() - 12):m.start()], text[max(0, m.start() - 30):m.end()]


def test_readme_first_screen():
    text = _readme()
    first_screen = text[: text.find("## ", text.find("## ") + 3)]   # 第二个二级标题之前
    assert "模拟数据" in first_screen and "Aurora Wallet" in first_screen and "标准答案" in first_screen
    for keyword in ["增长指标体系", "留存", "流失", "召回", "对接产品", "运营", "概率", "统计", "SQL", "Excel", "BI", "可视化"]:
        assert keyword in text, keyword
    for phrase in ["pip install -r requirements.txt", "python run_all.py", "dashboard/index.html",
                   "钱包增长专题分析报告.md", "增长模型.xlsx", "Windows"]:
        assert phrase in text, phrase


def _public_texts():
    """公开仓库里所有给人看的文字（tests/ 除外：这里要写出禁用词清单）。"""
    paths = [README, README_EN, REPORT, DASHBOARD, ROOT / "config.py", ROOT / "run_all.py", ROOT / "requirements.txt",
             *ROOT.glob("docs/*.md"), *ROOT.glob("sql/*.sql"), *ROOT.glob("src/**/*.py"), *ROOT.glob("src/**/*.md"),
             *ROOT.glob("src/**/*.html"), *ROOT.glob("src/**/*.js"), *ROOT.glob("src/**/*.css"),
             *ROOT.glob("tools/**/*.py"), *ROOT.glob("outputs/tables/*.csv"), *ROOT.glob("data/sample/*.csv")]
    for path in paths:
        yield path.name, path.read_text(encoding="utf-8")
    for nb in ROOT.glob("notebooks/*.ipynb"):
        for cell in json.loads(nb.read_text(encoding="utf-8"))["cells"]:
            yield nb.name, "".join(cell["source"])
            for out in cell.get("outputs", []):            # 只扫文字输出，不扫图片的 base64
                yield nb.name, "".join(out.get("text", "")) + "".join(out.get("data", {}).get("text/plain", ""))
    wb = openpyxl.load_workbook(EXCEL)
    for ws in wb.worksheets:
        yield EXCEL.name, ws.title + " ".join(str(c.value) for row in ws.iter_rows() for c in row
                                              if isinstance(c.value, str))


def test_no_banned_wording():
    """禁用词扫描"""
    hits = [(name, word) for name, text in _public_texts() for word in BANNED if word in text.lower()]
    assert hits == []


def test_run_all_exposes_main_and_runs_notebooks_in_order():
    import run_all

    assert callable(run_all.main)
    cmd = run_all.nbconvert_command(ROOT / "notebooks" / "01_retention_incident.ipynb")
    assert "--ExecutePreprocessor.record_timing=False" in cmd and "--inplace" in cmd
    names = [p.name for p in run_all.NOTEBOOKS]
    assert names == sorted(names) and len(names) == 5 and names[0].startswith("01_")
    assert [s[0] for s in run_all.STEPS] == ["simulate", "warehouse", "sql", "notebooks", "inputs", "dashboard",
                                             "excel", "docs"]


def test_code_is_windows_safe():
    # 不写死本机路径；所有 .py 的 open()/read_text()/write_text() 都写明 UTF-8
    for path in [ROOT / "run_all.py", ROOT / "config.py", *ROOT.glob("src/**/*.py"), *ROOT.glob("tools/**/*.py")]:
        text = path.read_text(encoding="utf-8")
        assert "/home/" not in text and "C:\\" not in text, path.name
        for call in re.findall(r"(?:open|read_text|write_text)\([^)]*\)", text):
            assert "encoding" in call or "rb" in call or "wb" in call, f"{path.name}: {call}"
    assert "os.path" not in (ROOT / "run_all.py").read_text(encoding="utf-8")
    assert (ROOT / ".gitattributes").exists()


def test_notebooks_have_no_timing_metadata():
    for nb in ROOT.glob("notebooks/*.ipynb"):
        for cell in json.loads(nb.read_text(encoding="utf-8"))["cells"]:
            assert "execution" not in cell.get("metadata", {}), nb.name


@pytest.mark.parametrize("phrase", ["推送 + 券", "CI 含 0", "非实测", "长期价值未经验证"])
def test_key_number_caveats_reach_the_report(phrase):
    # key_numbers 的 note 里写的限定词，报告里也要出现（数字走到哪里，注意事项跟到哪里）
    assert phrase in _report()
