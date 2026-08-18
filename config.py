"""项目全局常量：路径、随机种子、模拟时间范围、实验日期。

解决什么问题：所有脚本都从这里读取同一套常量，换电脑（Windows/macOS/Linux）也不需要改代码。
路径全部用 pathlib 基于本文件所在目录计算，不写死任何绝对路径。
"""
from datetime import date
from pathlib import Path

# ---------- 随机种子：同一个种子 → 完全相同的数据 ----------
SEED = 2026

# ---------- 路径 ----------
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"                  # 模拟出的业务表（parquet，不提交 git）
GT_DIR = DATA_DIR / "ground_truth"          # 标准答案（parquet，不提交 git，只在评估时读）
SAMPLE_DIR = DATA_DIR / "sample"            # 每张表 ≤1000 行的样例 CSV（提交 git，方便浏览）
WAREHOUSE_PATH = DATA_DIR / "warehouse.duckdb"
OUTPUTS_DIR = ROOT / "outputs"

# ---------- 模拟范围 ----------
SIM_START = date(2026, 1, 1)                # 第 0 天（UTC）
SIM_END = date(2026, 6, 30)                 # 最后一天（含）
N_DAYS = (SIM_END - SIM_START).days + 1     # 181 天
N_SIGNUPS = 66_500                          # 期望的"开始注册"人数；约 90% 完成注册 → 约 6 万注册用户

# ---------- 召回实验（GT5） ----------
EXPERIMENT_ID = "recall_bridge_coupon_2026_05"
EXP_ASSIGN_DATE = date(2026, 5, 15)         # 当天 00:00 UTC 对"已流失"用户随机分组
EXP_WINDOW_DAYS = 14                        # 观察 14 天内是否回流（5-15 ~ 5-28，6-30 前结束）
CHURN_INACTIVE_DAYS = 21                    # 入组规则：分组前连续 21 个自然日没有 app_open

# ---------- 输出 ----------
TABLES_DIR = OUTPUTS_DIR / "tables"         # 所有结果表（CSV，提交 git）
FIGURES_DIR = OUTPUTS_DIR / "figures"       # 所有图（PNG，提交 git）
KEY_NUMBERS_PATH = TABLES_DIR / "key_numbers.csv"   # 报告/看板/Excel 的唯一数字来源

# ---------- 专题分析的口径参数（集中放这里：改一处，所有 notebook 和测试一起变） ----------
RETURN_WINDOW_DAYS = 14                     # 回流窗口：与召回实验主指标同口径（沉默后 14 天内回来）
CHURN_RETURN_THRESHOLD = 0.20               # 流失定义的业务规则：沉默 k 天后，14 天内自然回流率 < 20% 的最小 k
LTV_WINDOW_DAYS = 90                        # 渠道 LTV 用注册后 90 天净手续费（只用观察满 90 天的 cohort）
ACTIVATION_WINDOW_HOURS = 72                # aha 行为要在完成注册后 72 小时内做完
ACTIVATION_OUTCOME_DAY = 30                 # 激活分析的结果指标：D30 留存
# 流失模型：多个较早的快照做训练，一个较晚的快照做测试（按时间切分，不随机切分）
CHURN_TRAIN_SNAPSHOTS = ("2026-02-15", "2026-03-01", "2026-03-15", "2026-04-01")
CHURN_TEST_SNAPSHOT = "2026-06-01"
# 召回实验：事前约定的检验参数
EXP_ALPHA = 0.05                            # 双侧显著性水平
EXP_POWER = 0.80                            # 功效
EXP_MDE = 0.05                              # 事前约定的最小有业务意义的提升：+5pp（理由见 notebook 05 第 1 节）
EXP_PRE_PERIOD_DATE = date(2026, 4, 30)     # 事前功效分析用的"伪分组日"：它的 14 天窗口在实验开始前结束
# 价值分层（业务口径，与 exp_assignment.value_tier 一致，见 docs/data_dictionary.md）：分组前累计成功充值
VALUE_TIER_HIGH_MIN_USD = 200               # ≥ $200 为 high
VALUE_TIER_MID_MIN_USD = 20                 # $20–200 为 mid，< $20 为 low
# 版本事故监控：连续告警天数规则 + "严重度快速通道"
INCIDENT_MIN_ALERT_DAYS = 3                 # 普通告警要累计 3 个告警日才确认（单日告警可能是随机波动）
INCIDENT_FAST_PATH_Z = -6.0                 # 单日 z ≤ −6 立即确认：正态下单侧概率约 1e-9，一年几百次检查几乎不会误报
