"""把模拟出的 parquet 装进 DuckDB 数据仓库：python -m src.warehouse.build_warehouse

背景：分析师平时写 SQL 面对的是"仓库里的表"，不是散落的文件。这里：
1. 用明确的建表语句（列类型 + 主键）建 main schema 的业务表 —— 表结构就是和下游约定的"接口"；
2. 标准答案放进单独的 gt schema，分析时只查 main，评估时才查 gt，物理上隔离防止"偷看答案"；
3. 导出样例 CSV 到 data/sample/（每张表 ≤1000 行），方便在 GitHub 上直接浏览。
   样例是"约 18 个用户的全部数据"，而不是每张表各抽一些行：这样样例之间能 join，能看清一个人的完整旅程。
重复运行会先删除旧库再重建，结果完全一致。
"""
import argparse
import time
from pathlib import Path

import duckdb

from config import GT_DIR, RAW_DIR, SAMPLE_DIR, WAREHOUSE_PATH

# 主 schema 的建表语句：列名和类型是后续任务依赖的契约（可以加列，不能改名）
MAIN_DDL = {
    "users": """
        user_id BIGINT PRIMARY KEY, register_ts TIMESTAMP, signup_method VARCHAR, channel VARCHAR,
        country_tier VARCHAR, device_os VARCHAR, app_version_at_signup VARCHAR,
        acquisition_cost_usd DOUBLE, register_complete_ts TIMESTAMP, is_registered BOOLEAN""",
    "events": """
        event_id BIGINT PRIMARY KEY, user_id BIGINT, event_ts TIMESTAMP, event_name VARCHAR,
        app_version VARCHAR, device_os VARCHAR, session_id BIGINT, error_code VARCHAR""",
    "transactions": """
        tx_id BIGINT PRIMARY KEY, user_id BIGINT, tx_ts TIMESTAMP, tx_type VARCHAR, chain VARCHAR,
        token VARCHAR, amount_usd DOUBLE, fee_usd DOUBLE, gas_usd DOUBLE, gas_sponsored BOOLEAN,
        status VARCHAR, fail_reason VARCHAR, coupon_discount_usd DOUBLE""",
    "app_releases": "version VARCHAR, device_os VARCHAR, release_ts TIMESTAMP, notes VARCHAR",
    "market_index_daily": "date DATE PRIMARY KEY, crypto_index DOUBLE",
    "exp_assignment": """
        user_id BIGINT PRIMARY KEY, experiment_id VARCHAR, exp_group VARCHAR, assigned_ts TIMESTAMP,
        value_tier VARCHAR, coupon_value_usd DOUBLE, coupon_redeemed_ts TIMESTAMP""",
    "balance_daily": "user_id BIGINT, date DATE, net_worth_usd DOUBLE, PRIMARY KEY (user_id, date)",
}

# 样例用户：按"故事"挑人（确定性，同一份数据永远挑出同一批人）。
# cost 越小越优先：事件数接近 25、余额快照行少 —— 为的是这些人的全部行加起来也不超过 1000 行，不被截断。
SAMPLE_PICK_SQL = """
CREATE TEMP TABLE sample_users AS
WITH ev AS (SELECT user_id, COUNT(*) AS n_ev FROM main.events GROUP BY 1),
bal AS (SELECT user_id, COUNT(*) AS n_bal FROM main.balance_daily GROUP BY 1),
dep AS (SELECT DISTINCT user_id FROM main.transactions WHERE tx_type = 'deposit' AND status = 'success'),
gt2 AS (SELECT start_ts, end_ts FROM gt.incidents WHERE gt_id = 'GT2'),
u AS (
    SELECT u.*, dep.user_id IS NOT NULL AS depositor,
           abs(coalesce(n_ev, 0) - 25) + coalesce(n_bal, 0) / 2.0 AS cost,
           (u.device_os = 'Android' AND u.signup_method = 'phone'
            AND u.register_ts >= gt2.start_ts AND u.register_ts < gt2.end_ts) AS in_gt2
    FROM main.users u CROSS JOIN gt2
    LEFT JOIN ev USING (user_id) LEFT JOIN bal USING (user_id) LEFT JOIN dep USING (user_id)
),
ranked AS (
    SELECT *, row_number() OVER (PARTITION BY channel, depositor ORDER BY cost, user_id) AS rk_channel
    FROM u WHERE is_registered
),
e AS (SELECT u.*, x.exp_group, x.coupon_redeemed_ts, x.value_tier FROM u JOIN main.exp_assignment x USING (user_id)),
picks AS (
    -- 每个渠道 2 人：一个充过值的、一个注册了但没充值的
    SELECT user_id FROM ranked WHERE rk_channel = 1
    -- GT2 事故窗口内的 Android 手机号注册：一个注册成功、一个卡在验证码放弃了
    UNION ALL (SELECT user_id FROM u WHERE in_gt2 AND is_registered ORDER BY cost, user_id LIMIT 1)
    UNION ALL (SELECT user_id FROM u WHERE in_gt2 AND NOT is_registered ORDER BY cost, user_id LIMIT 1)
    -- 召回实验：用了券的实验组、没用券的实验组、对照组各一人
    UNION ALL (SELECT user_id FROM e WHERE exp_group = 'treatment' AND coupon_redeemed_ts IS NOT NULL
               ORDER BY cost, user_id LIMIT 1)
    UNION ALL (SELECT user_id FROM e WHERE exp_group = 'treatment' AND coupon_redeemed_ts IS NULL
               ORDER BY cost, user_id LIMIT 1)
    UNION ALL (SELECT user_id FROM e WHERE exp_group = 'control' ORDER BY cost, user_id LIMIT 1)
    -- 高 / 中价值层各取实验组、对照组一人（否则样例里只有低价值层）
    UNION ALL (SELECT user_id FROM e WHERE value_tier = 'high' AND exp_group = 'treatment' ORDER BY cost, user_id LIMIT 1)
    UNION ALL (SELECT user_id FROM e WHERE value_tier = 'high' AND exp_group = 'control' ORDER BY cost, user_id LIMIT 1)
    UNION ALL (SELECT user_id FROM e WHERE value_tier = 'mid' AND exp_group = 'treatment' ORDER BY cost, user_id LIMIT 1)
    UNION ALL (SELECT user_id FROM e WHERE value_tier = 'mid' AND exp_group = 'control' ORDER BY cost, user_id LIMIT 1)
    -- 事故窗口之外、正常情况下放弃注册的人
    UNION ALL (SELECT user_id FROM u WHERE NOT in_gt2 AND NOT is_registered ORDER BY cost, user_id LIMIT 1)
)
SELECT DISTINCT user_id FROM picks
"""
SAMPLE_USERS = "SELECT user_id FROM sample_users"
SAMPLE_QUERIES = {
    "users": f"SELECT * FROM main.users WHERE user_id IN ({SAMPLE_USERS}) ORDER BY user_id",
    "events": f"SELECT * FROM main.events WHERE user_id IN ({SAMPLE_USERS}) ORDER BY user_id, event_id",
    "transactions": f"SELECT * FROM main.transactions WHERE user_id IN ({SAMPLE_USERS}) ORDER BY user_id, tx_id",
    "app_releases": "SELECT * FROM main.app_releases ORDER BY release_ts, device_os",
    "market_index_daily": "SELECT * FROM main.market_index_daily ORDER BY date",
    "exp_assignment": f"SELECT * FROM main.exp_assignment WHERE user_id IN ({SAMPLE_USERS}) ORDER BY user_id",
    "balance_daily": f"SELECT * FROM main.balance_daily WHERE user_id IN ({SAMPLE_USERS}) ORDER BY user_id, date",
}
SAMPLE_MAX_ROWS = 1000


def load_main(con, raw_dir):
    for table, ddl in MAIN_DDL.items():
        con.execute(f"CREATE TABLE main.{table} ({ddl})")
        # BY NAME：按列名对齐并转换成建表时声明的类型（parquet 里多一列或少一列都会直接报错）
        con.execute(f"INSERT INTO main.{table} BY NAME SELECT * FROM read_parquet(?)",
                    [str(raw_dir / f"{table}.parquet")])


def load_gt(con, gt_dir):
    con.execute("CREATE SCHEMA gt")
    for path in sorted(Path(gt_dir).glob("*.parquet")):
        con.execute(f"CREATE TABLE gt.{path.stem} AS SELECT * FROM read_parquet(?)", [str(path)])


def export_samples(con, sample_dir):
    sample_dir = Path(sample_dir)
    sample_dir.mkdir(parents=True, exist_ok=True)
    con.execute(SAMPLE_PICK_SQL)
    for table, query in SAMPLE_QUERIES.items():
        out = sample_dir / f"{table}.csv"
        n = con.execute(f"SELECT COUNT(*) FROM ({query})").fetchone()[0]
        if n > SAMPLE_MAX_ROWS:   # 截断会让"一个人的完整旅程"缺页，至少要让人看见
            print(f"  注意：样例 {table} 有 {n} 行，只导出前 {SAMPLE_MAX_ROWS} 行")
        con.execute(f"COPY ({query} LIMIT {SAMPLE_MAX_ROWS}) TO '{out.as_posix()}' "
                    "(HEADER, DELIMITER ',')")  # DuckDB 写出的 CSV 默认就是 UTF-8


def build_warehouse(raw_dir=RAW_DIR, gt_dir=GT_DIR, db_path=WAREHOUSE_PATH, sample_dir=SAMPLE_DIR):
    """parquet → DuckDB（main + gt 两个 schema），可选导出样例 CSV。返回数据库路径。"""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for p in (db_path, db_path.with_name(db_path.name + ".wal")):
        p.unlink(missing_ok=True)                     # 安全覆盖：先删旧库
    with duckdb.connect(str(db_path)) as con:
        load_main(con, Path(raw_dir))
        load_gt(con, gt_dir)
        if sample_dir is not None:
            export_samples(con, sample_dir)
    return db_path


def table_counts(db_path):
    """[(schema, 表名, 行数), ...]，用于构建后核对。"""
    with duckdb.connect(str(db_path), read_only=True) as con:
        tables = con.execute("SELECT schema_name, table_name FROM duckdb_tables() "
                             "ORDER BY schema_name, table_name").fetchall()
        return [(s, t, con.execute(f"SELECT COUNT(*) FROM {s}.{t}").fetchone()[0]) for s, t in tables]


def main():
    parser = argparse.ArgumentParser(description="parquet → DuckDB 仓库")
    parser.add_argument("--db", type=Path, default=WAREHOUSE_PATH)
    args = parser.parse_args()
    t0 = time.perf_counter()
    db = build_warehouse(db_path=args.db)
    for schema, table, n in table_counts(db):
        print(f"  {schema}.{table:<22} {n:>12,} 行")
    print(f"完成，用时 {time.perf_counter() - t0:.1f} 秒：{db}")


if __name__ == "__main__":
    main()
