"""DuckDB 仓库测试：用小规模数据走一遍 parquet → DuckDB，检查列类型、主键、gt 独立 schema、样例 CSV。"""
import duckdb
import pandas as pd
import pytest

from src.simulate.generate import write_outputs
from src.warehouse.build_warehouse import build_warehouse

EXPECTED_TYPES = {
    "users": {"user_id": "BIGINT", "register_ts": "TIMESTAMP", "signup_method": "VARCHAR",
              "channel": "VARCHAR", "country_tier": "VARCHAR", "device_os": "VARCHAR",
              "app_version_at_signup": "VARCHAR", "acquisition_cost_usd": "DOUBLE"},
    "events": {"event_id": "BIGINT", "user_id": "BIGINT", "event_ts": "TIMESTAMP",
               "event_name": "VARCHAR", "app_version": "VARCHAR", "device_os": "VARCHAR",
               "session_id": "BIGINT", "error_code": "VARCHAR"},
    "transactions": {"tx_id": "BIGINT", "user_id": "BIGINT", "tx_ts": "TIMESTAMP",
                     "tx_type": "VARCHAR", "chain": "VARCHAR", "token": "VARCHAR",
                     "amount_usd": "DOUBLE", "fee_usd": "DOUBLE", "gas_sponsored": "BOOLEAN",
                     "status": "VARCHAR", "fail_reason": "VARCHAR", "gas_usd": "DOUBLE",
                     "coupon_discount_usd": "DOUBLE"},
    "app_releases": {"version": "VARCHAR", "device_os": "VARCHAR", "release_ts": "TIMESTAMP",
                     "notes": "VARCHAR"},
    "market_index_daily": {"date": "DATE", "crypto_index": "DOUBLE"},
    "exp_assignment": {"user_id": "BIGINT", "experiment_id": "VARCHAR", "exp_group": "VARCHAR",
                       "assigned_ts": "TIMESTAMP", "value_tier": "VARCHAR",
                       "coupon_value_usd": "DOUBLE", "coupon_redeemed_ts": "TIMESTAMP"},
}


@pytest.fixture(scope="module")
def warehouse(small_data, tmp_path_factory):
    root = tmp_path_factory.mktemp("wh")
    write_outputs(small_data, root / "raw", root / "ground_truth")
    db = build_warehouse(root / "raw", root / "ground_truth", root / "warehouse.duckdb",
                         sample_dir=root / "sample")
    return root, db


def test_main_tables_have_contract_types(warehouse):
    _, db = warehouse
    with duckdb.connect(str(db), read_only=True) as con:
        for table, cols in EXPECTED_TYPES.items():
            got = dict(con.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'main' AND table_name = ?", [table]).fetchall())
            for col, typ in cols.items():
                assert got.get(col) == typ, f"{table}.{col}: 期望 {typ}，实际 {got.get(col)}"


def test_row_counts_match_parquet(warehouse, small_data):
    _, db = warehouse
    with duckdb.connect(str(db), read_only=True) as con:
        for table, df in small_data["main"].items():
            n = con.execute(f"SELECT COUNT(*) FROM main.{table}").fetchone()[0]
            assert n == len(df), table


def test_primary_keys_enforced(warehouse):
    _, db = warehouse
    with duckdb.connect(str(db), read_only=True) as con:
        pks = con.execute("SELECT table_name FROM duckdb_constraints() "
                          "WHERE constraint_type='PRIMARY KEY' AND schema_name='main'").fetchall()
    assert {"users", "events", "transactions"} <= {t for (t,) in pks}


def test_gt_lives_in_separate_schema(warehouse):
    _, db = warehouse
    with duckdb.connect(str(db), read_only=True) as con:
        rows = con.execute("SELECT table_schema, table_name FROM information_schema.tables").fetchall()
    gt_tables = {t for s, t in rows if s == "gt"}
    main_tables = {t for s, t in rows if s == "main"}
    assert {"user_labels", "incidents", "experiment_truth", "churn_drivers"} <= gt_tables
    assert not (gt_tables & main_tables), "gt 表不应出现在 main schema"


def test_sample_csvs_small(warehouse):
    root, _ = warehouse
    for table in EXPECTED_TYPES:
        path = root / "sample" / f"{table}.csv"
        assert path.exists(), path
        df = pd.read_csv(path, encoding="utf-8")
        assert 0 < len(df) <= 1000


def test_rebuild_is_safe(warehouse):
    """再次构建（已有 .duckdb 文件）应该安全覆盖，行数不变。"""
    root, db = warehouse
    build_warehouse(root / "raw", root / "ground_truth", db, sample_dir=root / "sample")
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("SELECT COUNT(*) FROM main.users").fetchone()[0] > 0


def test_table_counts_lists_both_schemas(warehouse, small_data):
    """构建完成后打印的行数清单：两个 schema 都在，且行数与数据一致。"""
    from src.warehouse.build_warehouse import table_counts
    _, db = warehouse
    counts = {(s, t): n for s, t, n in table_counts(db)}
    assert counts[("main", "users")] == len(small_data["main"]["users"])
    assert ("gt", "experiment_truth") in counts


def test_sample_is_a_coherent_user_subset(warehouse):
    """样例是"一小撮用户的全部数据"：其他表里的 user_id 都在样例 users 里，覆盖所有渠道，且有实验用户。"""
    root, _ = warehouse
    read = lambda t: pd.read_csv(root / "sample" / f"{t}.csv", encoding="utf-8")  # noqa: E731
    users = read("users")
    for table in ("events", "transactions", "exp_assignment", "balance_daily"):
        assert set(read(table)["user_id"]) <= set(users["user_id"]), table
        assert len(read(table)) < 1000, f"{table} 被 LIMIT 截断，样例用户的数据不完整"
    assert users["channel"].nunique() == 6
    assert len(read("exp_assignment")) > 0 and (~users["is_registered"]).any()
    assert len(users) <= 30
