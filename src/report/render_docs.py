"""报告和 README 的生成器：模板 + key_numbers.csv → Markdown（看板的结论文字也用同一套）。

背景：
    报告里的数字如果是手打的，改一次参数、重跑一次模型，报告就悄悄过期了，而且没人发现。
    所以报告和 README 都写成模板：数字一律写成 {指标名:格式} 占位符，从 outputs/tables/key_numbers.csv 填入。
    再用 untraced_numbers() 扫一遍生成结果：除了占位符填进来的数字，只允许 allowed_literals() 里
    少数几个口径参数（例如"D30""14 天回流"，都来自 config.py）。出现任何别的数字就报错——
    这样"报告里的每个数字都能追溯到 key_numbers.csv"是被测试保证的，而不是靠自觉。

模板语法（就是 Python 的 str.format）：
    {exp_uplift_high:.1f}        → 5.3
    {kpi_registered_users:,}     → 59,462
    {incident_avoidable_share_3day_rule:.1%} → 77.4%
    {market_shock_dau_change_pct!m:.0f} → 31（!m = 取绝对值："下降 31%"比"下降 −31%"好读）
    {{ 和 }} 表示字面的花括号。
"""
import re
import string
from pathlib import Path

import config
from src.analysis.ltv_curve import N_MONTHS
from src.common.key_numbers import load_key_values
from src.excel.models import HORIZON_MONTHS

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
REPORT_PATH = config.ROOT / "report" / "钱包增长专题分析报告.md"
README_PATH = config.ROOT / "README.md"
README_EN_PATH = config.ROOT / "README_EN.md"
DOCS = [(TEMPLATES_DIR / "README.md", README_PATH), (TEMPLATES_DIR / "report.md", REPORT_PATH),
        (TEMPLATES_DIR / "README_EN.md", README_EN_PATH)]
GENERATED_NOTE = ("<!-- 本文件由 python run_all.py 自动生成：模板在 src/report/templates/，"
                  "数字来自 outputs/tables/key_numbers.csv。请改模板，不要直接改本文件。 -->\n")
MARK_START, MARK_END = "\x00", "\x01"           # 标记"由占位符填入"的数字，只在检查时使用


class _Formatter(string.Formatter):
    def __init__(self, mark):
        super().__init__()
        self.mark = mark

    def convert_field(self, value, conversion):
        if conversion == "m":                  # !m：绝对值
            return abs(value)
        return super().convert_field(value, conversion)

    def format_field(self, value, format_spec):
        text = format(value, format_spec)
        return f"{MARK_START}{text}{MARK_END}" if self.mark else text


def render(template, values, mark=False, note=True):
    """把模板里的 {指标名:格式} 换成 key_numbers 的数值。mark=True 时给填入的数字加上标记（供检查用）。"""
    text = _Formatter(mark).vformat(template, (), values)
    return GENERATED_NOTE + text if note else text


def allowed_literals():
    """允许直接写在模板里的"数字"：指标名和口径参数（来自 config.py / 模型常量），不是分析结果。"""
    return [
        "D1", "D7", "D14", "D30", "LTV90", "LTV12", "W4", "ERC-4337", "GT1", "GT2", "GT3", "GT4", "GT5", "GT6",
        f"{config.RETURN_WINDOW_DAYS} 天", f"{config.LTV_WINDOW_DAYS} 天", f"{config.ACTIVATION_WINDOW_HOURS} 小时",
        f"{config.EXP_WINDOW_DAYS} 天", f"{config.CHURN_INACTIVE_DAYS} 天", f"{N_MONTHS} 个月", f"前 {N_MONTHS} 个月",
        f"第 {N_MONTHS + 1} 个月", f"{HORIZON_MONTHS} 个月",
        f"z ≤ {config.INCIDENT_FAST_PATH_Z:g}".replace("-", "−"),                # 快速通道阈值
        f"累计 {config.INCIDENT_MIN_ALERT_DAYS} 个告警日", f"{config.INCIDENT_MIN_ALERT_DAYS} 日规则",
        f"{1 - config.EXP_ALPHA:.0%} CI", f"{1 - config.EXP_ALPHA:.0%} 置信区间",
        f"{config.CHURN_RETURN_THRESHOLD:.0%}",                                  # 流失定义的业务阈值
        f"≥ ${config.VALUE_TIER_HIGH_MIN_USD}", f"${config.VALUE_TIER_MID_MIN_USD}–{config.VALUE_TIER_HIGH_MIN_USD}",
        f"< ${config.VALUE_TIER_MID_MIN_USD}",                                   # 价值分层的业务口径
        f"{config.SIM_START:%Y-%m-%d}", f"{config.SIM_END:%Y-%m-%d}", f"{config.N_DAYS} 天",
        f"随机种子 {config.SEED}", f"SEED = {config.SEED}",
        "10% 长期对照组",                                                          # holdout 方案的设计参数
        "30 天窗口", "CI 含 0", "CI 不含 0", *[f"notebook 0{i}" for i in range(1, 6)],  # 短窗口对照、区间是否跨 0、文件名
        "7 天内", "1 人", "1 笔", "一美元", "每 30 天",                            # 漏斗时间窗（sql/14）、单位说法
        "Python 3.13", "Windows 10/11", "01→05", "01 → 05",
        f"{config.RETURN_WINDOW_DAYS}-day", f"{config.LTV_WINDOW_DAYS} days", f"{config.ACTIVATION_WINDOW_HOURS} hours",
        "CI includes 0",                                                          # 英文版 README 的口径写法（与上面的中文写法一一对应）
    ]


def untraced_numbers(marked):
    """返回 marked（render(..., mark=True) 的结果）里不能追溯到 key_numbers 的数字。"""
    text = re.sub(f"{MARK_START}.*?{MARK_END}", " ", marked, flags=re.S)   # 占位符填入的数字
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)                     # HTML 注释
    text = re.sub(r"```.*?```", " ", text, flags=re.S)                      # 代码块（命令、文件名）
    text = re.sub(r"`[^`\n]*`", " ", text)                                  # 行内代码（文件名、函数名、表名）
    text = re.sub(r"\]\([^)]*\)", "]", text)                                # 链接地址（图片文件名）
    text = re.sub(r"^(#+\s*)\d+(\.\d+)*\.?\s", r"\1", text, flags=re.M)     # 章节编号 "## 1. " / "### 2.1 "
    text = re.sub(r"^(\s*)\d+\.\s", r"\1", text, flags=re.M)                # 有序列表编号 "1. "
    for literal in sorted(allowed_literals(), key=len, reverse=True):
        text = text.replace(literal, " ")
    return [t.rstrip(".,") for t in re.findall(r"\d[\d,.]*", text)]


def render_all():
    """生成 README.md 和报告；有不能追溯的数字就报错（不写文件）。"""
    values = load_key_values()
    for template_path, output in DOCS:
        template = template_path.read_text(encoding="utf-8")
        bad = untraced_numbers(render(template, values, mark=True))
        if bad:
            raise ValueError(f"{template_path.name} 里有不能追溯到 key_numbers.csv 的数字：{bad}")
        output.parent.mkdir(parents=True, exist_ok=True)
        text = render(template, values)
        output.write_text(text, encoding="utf-8", newline="\n")   # 统一 \n：Windows 上生成也和 git 一致
    return [output for _, output in DOCS]


if __name__ == "__main__":
    for path in render_all():
        print(f"已生成 {path.relative_to(config.ROOT).as_posix()}")
