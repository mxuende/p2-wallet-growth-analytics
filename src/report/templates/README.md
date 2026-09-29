English summary: [README_EN.md](README_EN.md)

# Aurora Wallet 钱包增长专题分析

这是我在一个虚构加密钱包 App（Aurora Wallet）上做的增长分析练习：搭一套指标体系，用 SQL 和 Python 查清四件事——新用户留存为什么掉、预算该投哪个渠道、流失用户值不值得召回、新用户的 aha 时刻是什么。产出是一份报告、一个离线看板、一个带活公式的 Excel 模型、五个跑好的 notebook，以及一批带注释的 SQL。

**先说清楚数据**：全部是模拟数据。Aurora Wallet 是虚构产品，{kpi_registered_users:,} 个注册用户和 2026-01-01 至 2026-06-30 的全部行为都由 `src/simulate/` 生成，参数依据写在 `docs/simulation_assumptions.md`，不对应任何真实公司。模拟器预埋了六个带标准答案的问题（GT1–GT6），也就是所谓"标准答案"；分析时不读它，只在报告最后的"与真值对照"里拿出来给方法打分。

![看板截图（浅色主题）](outputs/figures/dashboard.png)

看板在 [dashboard/index.html](dashboard/index.html)，是单个离线 HTML 文件，可以直接挂到 GitHub Pages；同一批 CSV（`outputs/tables/`）也可以拿到 Power BI 或 Tableau 里重建。

## 结论（模拟数据）

- **北极星指标**：周交易用户（WATU）在最近一周（{kpi_watu_last_week_start} 起）有 {kpi_watu_last_week:,} 人，占周活跃用户的 {kpi_watu_to_wau_last_week:.1%}。
- **留存下降是版本事故**：{incident_detect_start} 开始的 D1 下跌只发生在「Android × 手机号注册」这个组合上，根因是短信验证码超时，大约少了 {incident_lost_d1_users:.0f} 个 D1 活跃新用户。这里的"可避免损失"指：如果监控更早告警、更早回滚，本来能少损失的那部分 D1 用户。原规则要连续三个告警日才确认；我加了一条「z ≤ −6 快速通道」，某一天跌得特别显著（z ≤ −6）就第一天告警，不等三天，可避免的损失从 {incident_avoidable_share_3day_rule:.0%} 提高到 {incident_avoidable_share_fast_path:.0%}。另一次 DAU {market_shock_dau_change_pct:+.0f}% 是币价大跌造成的市场冲击（{market_shock_sig_drop_share:.0%} 的分组同时下跌），不是产品问题。
- **渠道**：LTV90/CAC 邀请是 {ltv90_cac_referral:.2f}，KOL 是 {ltv90_cac_kol:.2f}，社媒投放只有 {ltv90_cac_paid_social:.2f}，90 天内不回本；Excel 外推到第 {excel_payback_month_paid_social} 个月才回本，那是外推假设。我的建议是把社媒预算分批挪走一半。
- **召回**：推送加券让高、中价值层的 14 天回流分别提升 {exp_uplift_high:+.1f}pp 和 {exp_uplift_mid:+.1f}pp，低价值层 {exp_uplift_low:+.1f}pp（CI 含 0）。每多召回一个人的券钱：中价值层 ${exp_cost_per_incr_returner_mid:.2f}，远低于付费渠道 CAC；高价值层 ${exp_cost_per_incr_returner_high:.2f}，夹在应用商店 ${cac_app_store:.2f} 和社媒 ${cac_paid_social:.2f} 之间。收入端只是点估计、CI 含 0，回流者的长期价值没有验证过，所以**不能说券赚钱**；预算要不要转向召回，等 holdout 读数出来再定。
- **激活**：注册后 72 小时内完成「首充 + 生物识别 + 恢复备份」的用户 D30 是 {aha_d30:.1%}，其他用户 {non_aha_d30:.1%}；回归调整后仍差 {aha_adjusted_att_pp:.1f}pp。但这是观察性估计，不是因果效应，标准答案里的真实因果效应只有 {gt1_true_causal_att_pp:.2f}pp（真值）。新手引导到底能带来多少收益，得用实验定。

![版本事故时间线](outputs/figures/fig02_incident_timeline.png)

![渠道 LTV90/CAC](outputs/figures/fig06_channel_ltv_cac.png)

![召回实验分层提升](outputs/figures/fig11_experiment_uplift.png)

![激活：从直接差距到调整后估计](outputs/figures/fig08_aha_estimates.png)

完整分析见 [report/钱包增长专题分析报告.md](report/钱包增长专题分析报告.md)，模型见 [excel/增长模型.xlsx](excel/增长模型.xlsx)。

## 怎么做的

- **增长指标体系**：北极星指标选了 WATU，往下拆成注册、激活、交易、留存几层；每个指标的口径都写在 `docs/metrics_dictionary.md`，SQL 在 `sql/02` 到 `sql/03`，看板上的 KPI 卡片也直接引用同一套定义。
- **留存、流失与召回**：notebook 01 做 cohort 留存和流失定义（回流曲线），notebook 04 做流失预警模型（逻辑回归 AUC {churn_auc_logistic:.3f}），notebook 05 是召回 A/B 实验，含功效分析、分层效果、成本与护栏。
- **概率与统计**：z 检验监控、双重差分、Holm 多重比较校正、置信区间、模型校准、选择偏差，分布在 notebook 01、notebook 03、notebook 05 和对应的 `src/analysis/` 模块里。
- **SQL**：`sql/` 下是 DuckDB 查询，从窗口函数、cohort、RFM，到第 N 笔交易、连续活跃天数、漏斗步骤耗时，按由浅入深排列，结果落在 `outputs/tables/sql_*.csv`。
- **Excel**：`excel/增长模型.xlsx` 里有两个表，渠道 LTV/CAC 回本模型和召回 ROI 计算器。都是真实公式，改黄色输入格会自动重算，Excel 与 Python 交叉校验 {excel_crosscheck_n_consistent}/{excel_crosscheck_n_checks} 项一致，每个公式旁边有中文说明。
- **BI 与可视化**：`dashboard/index.html` 是单文件交互看板，有悬停提示、明暗主题和表格视图；`outputs/figures/` 里每张报告图都写明了结论。这些产出我是按"直接交给产品和运营能用"的标准做的，也能用来对接产品、运营的日常决策：事故监控规则、预算迁移比例、召回名单都可以直接执行。

## 本地跑起来

```
pip install -r requirements.txt
python run_all.py
```

- Windows 10/11（PowerShell 或 cmd）、macOS、Linux 都是这两条命令；我在 Python 3.13 上测过。要精确复现请用 `requirements-lock.txt`（`pip install -r requirements-lock.txt`）。
- `run_all.py` 的顺序是：模拟数据 → 建 DuckDB 仓库 → 执行 SQL → 按 01 → 05 的顺序跑完五个 notebook → 看板 → Excel → 按 `outputs/tables/key_numbers.csv` 重新生成报告和本 README。随机种子固定（SEED = 2026），重复运行结果逐字节相同。
- 想顺便跑测试：`python run_all.py --with-tests`，或者单独 `python -m pytest -q`。
- 只想看结果：直接打开报告、`dashboard/index.html`、Excel 和 `notebooks/` 里已经执行好的 notebook。
- CI 在 `.github/workflows/tests.yml`，每次推送和 PR 用 `requirements-lock.txt` 安装依赖并跑 `python -m pytest -q`。测试在全新克隆下通过，不依赖未提交的生成文件。

[![tests](https://github.com/mxuende/p2-wallet-growth-analytics/actions/workflows/tests.yml/badge.svg)](https://github.com/mxuende/p2-wallet-growth-analytics/actions/workflows/tests.yml)

## 用到的工具

Python（pandas、numpy、scipy、statsmodels、scikit-learn）、DuckDB SQL、matplotlib、Jupyter、openpyxl（Excel 公式）、原生 JavaScript 加内嵌 SVG（看板，无外部依赖）、pytest。

## 目录结构

```
config.py                  全局常量（路径、随机种子、口径参数）
run_all.py                 一键重跑
sql/                       由浅入深的查询，结果在 outputs/tables/sql_*.csv
notebooks/
  01_retention_incident    流失定义、版本事故下钻、市场冲击 vs 产品问题
  02_channel_quality       渠道 LTV90/CAC 与预算重分配
  03_activation            aha 时刻与选择偏差
  04_churn_model           流失预警模型
  05_recall_experiment     召回 A/B 实验：功效、分层效果、成本、护栏
src/
  simulate/                模拟器（业务表 + 标准答案）
  warehouse/               建 DuckDB 仓库、执行 SQL
  analysis/                各专题的分析函数（notebook 调用）
  dashboard/               看板模板与生成器
  excel/                   Excel 生成器 + 公式求值器（测试用）
  report/                  报告和 README 的模板与生成器
tools/build_notebooks/     生成 notebook 的脚本
dashboard/index.html       单文件看板（双击打开）
excel/增长模型.xlsx          渠道回本模型 + 召回 ROI 计算器
report/钱包增长专题分析报告.md
outputs/tables/            结果表；key_numbers.csv 是报告/README/看板/Excel 唯一的数字来源
outputs/figures/           报告用到的图
docs/                      模拟假设、数据字典、指标字典
data/sample/               每张表的样例 CSV（完整数据由 run_all.py 生成，不提交）
tests/                     pytest
```

## 还没弄完的

- 召回券的长期价值还没验证，等 holdout 读数出来再补一版。
- 渠道预算重分配只做了静态情景，后面想按周滚动看一次。

## 已知问题

- 模拟数据只能说明方法和思路，具体数字不能拿去对标任何真实产品；真实数据会更脏，埋点缺失、重复事件、时区问题都会出现。
- 数据生成器和分析是同一个人写的，自己出题自己答题，所以我用标准答案打分，并把每一处偏差都写进报告。比如激活的观察性估计就比真值高出一倍多。
- 只有召回是随机实验；渠道、激活、流失驱动因素的结论都只是相关不等于因果，需要实验验证。
