<!-- 本文件由 python run_all.py 自动生成：模板在 src/report/templates/，数字来自 outputs/tables/key_numbers.csv。请改模板，不要直接改本文件。 -->
# Aurora Wallet growth analytics (simulated)

English summary. The Chinese README is the main document.

This is a growth analytics project on a fictional crypto wallet app. All users and events are simulated; Aurora Wallet is not a real company. The project covers a retention and incident investigation, channel quality, activation, churn prediction, and a recall experiment.

**What is inside.** DuckDB SQL queries, Python analysis code, five executed notebooks, an offline HTML dashboard, an Excel model with live formulas, generated tables and figures, and a Chinese report.

**How to run.**

```
pip install -r requirements.txt
python run_all.py
```

The command regenerates the simulated data, warehouse, SQL outputs, notebooks, dashboard, Excel workbook, report and README. The random seed is fixed. Use `requirements-lock.txt` for exact package versions.

**Layout.** `src/` contains simulation, warehouse, analysis, dashboard, Excel and report modules. `sql/` contains the queries, `notebooks/` the narrative analysis, `dashboard/` the single-file dashboard, `excel/` the workbook, and `tests/` the test suite.
