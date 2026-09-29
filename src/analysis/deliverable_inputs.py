"""交付物的"取数"一步：生成看板 KPI 表和按月 LTV 表，再把 INPUT_SPECS 登记进 key_numbers.csv。

背景：
    看板、Excel、报告、README 只读 key_numbers.csv。它们需要的数字有一部分专题分析没有登记，
    这一步把缺的数字先存成结果表（outputs/tables/*.csv），再按"表 + 行 + 列"写进 key_numbers——
    和专题 notebook 完全同一套流程，所以"每个数字都能追溯到一张表"这条规矩不会被交付物破坏。

前提：仓库（data/warehouse.duckdb）、SQL 结果表、5 个 notebook 都已经跑完。
用法：python -m src.analysis.deliverable_inputs（run_all.py 会调用 build_deliverable_inputs()）。
"""
import pandas as pd

from config import TABLES_DIR
from src.analysis.data_access import connect, save_table
from src.analysis.deliverable_specs import INPUT_SPECS
from src.analysis.ltv_curve import check_sums_to_ltv90, monthly_ltv_by_channel
from src.common.key_numbers import rows_from_specs, upsert_key_numbers
from src.dashboard.kpis import build_kpi_table

LTV_SUM_TOLERANCE = 1e-5     # 3 个月加起来 vs notebook 02 的 LTV90（两张表各自保留 6 位小数）


def build_deliverable_inputs():
    """生成 dashboard_kpis.csv、ltv_monthly_by_channel.csv，并写入 key_numbers。返回写入的指标数。"""
    build_kpi_table()
    with connect() as con:
        monthly = save_table(monthly_ltv_by_channel(con), "ltv_monthly_by_channel.csv")
    ltv90 = pd.read_csv(TABLES_DIR / "channel_ltv_cac_90d.csv", encoding="utf-8")
    gap = check_sums_to_ltv90(monthly, ltv90)
    if gap > LTV_SUM_TOLERANCE:      # 口径不一致时宁可报错，也不能让 Excel 和报告用两套 LTV
        raise AssertionError(f"按月拆开的 LTV 加起来和 LTV90 差了 {gap}：两边口径不一致")
    rows = rows_from_specs(INPUT_SPECS)
    upsert_key_numbers(rows)
    return len(rows)


if __name__ == "__main__":
    print(f"已写入 {build_deliverable_inputs()} 个关键数字")
