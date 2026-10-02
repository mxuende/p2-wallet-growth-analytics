"""看板首屏 KPI：从 SQL 结果表里挑出"最近一个完整周"等几个头条数字，存成 outputs/tables/dashboard_kpis.csv。

背景：
    看板、README 的第一行数字（北极星 WATU、注册用户数、D1/D30、首充转化……）也必须能追溯。
    这些数字原本散在 sql_03 / sql_07 / sql_14 几张表里，而且"最近一个完整周"是哪一周要从数据里判断
    （不能写死日期——换一份数据就错了）。所以这里用代码挑出来、写成一张一行一个指标的小表，
    再由 src/analysis/deliverable_specs.py 按"表 + 行 + 列"登记进 key_numbers.csv。看板只从 key_numbers 取数。

用法：run_all.py 在 SQL 跑完之后调用 build_kpi_table()。
"""
import pandas as pd

from config import TABLES_DIR

KPI_CSV = TABLES_DIR / "dashboard_kpis.csv"


def _read(name):
    return pd.read_csv(TABLES_DIR / name, encoding="utf-8")


def kpi_rows():
    """[(kpi, value, 来源表, 口径说明), ...]。value 全是数字；"最近一个完整周"的日期单独放在 week_start 列。"""
    week = _read("sql_03_weekly_north_star.csv")
    full = week[week["is_full_week"].astype(str) == "True"].reset_index(drop=True)
    last, prev, first = full.iloc[-1], full.iloc[-2], full.iloc[0]
    cohort = _read("sql_07_cohort_retention.csv").set_index("cohort_week").loc["ALL"]
    funnel = _read("sql_14_activation_funnel.csv").set_index("step_name")
    daily = _read("sql_02_daily_kpi.csv")
    s03, s07, s14, s02 = ("sql_03_weekly_north_star.csv", "sql_07_cohort_retention.csv",
                          "sql_14_activation_funnel.csv", "sql_02_daily_kpi.csv")
    return [
        ("watu_last_week", int(last["watu"]), s03, "北极星：最近一个完整周的 WATU（周活跃交易用户）"),
        ("watu_prev_week", int(prev["watu"]), s03, "上一个完整周的 WATU"),
        ("watu_wow_change_pct", (last["watu"] / prev["watu"] - 1) * 100, s03, "WATU 周环比（%）"),
        ("watu_first_full_week", int(first["watu"]), s03, "第一个完整周的 WATU（起点）"),
        ("wau_last_week", int(last["wau"]), s03, "最近一个完整周的 WAU（周活跃）"),
        ("watu_to_wau_last_week", float(last["watu_to_wau"]), s03, "最近一个完整周 WATU / WAU"),
        ("net_fee_last_week", float(last["net_fee_revenue_usd"]), s03, "最近一个完整周净手续费收入（USD）"),
        ("net_fee_per_watu_last_week", float(last["net_fee_per_watu_usd"]), s03, "最近一个完整周每个 WATU 的净手续费（USD）"),
        ("registered_users", int(cohort["cohort_size"]), s07, "半年内完成注册的用户数"),
        ("d1_retention_all", float(cohort["d1_retention"]), s07, "全体注册用户 D1 留存（只含观察满 1 天的人）"),
        ("d7_retention_all", float(cohort["d7_retention"]), s07, "全体注册用户 D7 留存（只含观察满 7 天的人）"),
        ("d30_retention_all", float(cohort["d30_retention"]), s07, "全体注册用户 D30 留存（只含观察满 30 天的人）"),
        ("funnel_started", int(funnel.loc["register_start", "users"]), s14, "激活漏斗第 1 步：开始注册（7 天窗口观察满）"),
        ("funnel_start_to_deposit", float(funnel.loc["first_deposit", "pct_of_step1"]), s14, "开始注册 → 7 天内首充"),
        ("funnel_wallet_to_deposit", float(funnel.loc["first_deposit", "step_conversion"]), s14,
         "建好钱包 → 首充（漏斗里流失最多的一步）"),
        ("funnel_start_to_trade", float(funnel.loc["first_trade", "pct_of_step1"]), s14, "开始注册 → 7 天内首笔交易"),
        ("dau_max", int(daily["dau"].max()), s02, "半年内单日 DAU 最高值"),
    ]


def kpi_week_start():
    """最近一个完整周的周一日期（字符串）。"""
    week = _read("sql_03_weekly_north_star.csv")
    return str(week[week["is_full_week"].astype(str) == "True"]["week_start"].iloc[-1])


def build_kpi_table(path=KPI_CSV):
    """写出 dashboard_kpis.csv（kpi, value, source_table, definition），返回 DataFrame。"""
    rows = kpi_rows()
    table = pd.DataFrame(rows, columns=["kpi", "value", "source_table", "definition"], dtype=object)
    # dtype=object：整数写成 4224 而不是 4224.0
    table["value"] = pd.Series([round(float(v), 6) if isinstance(v, float) else int(v) for v in table["value"]],
                               dtype=object)
    # 周指标记下是哪一周（看板标题写"截至 xx 周"）；其他指标留空
    week = kpi_week_start()
    table.insert(2, "week_start", ["" if not k.startswith(("watu_last", "wau_last", "net_fee")) else week
                                   for k in table["kpi"]])
    table.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")
    return table


if __name__ == "__main__":
    print(build_kpi_table().to_string())
