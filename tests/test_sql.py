"""SQL 层测试：每个 .sql 都能跑、指标恒等式成立、留存结果能用手算验证。

三类测试：
1. test_every_sql_runs：对小规模仓库逐个执行全部 SQL，结果非空；并检查 SQL 没有读 gt 标准答案、头部有三段中文说明。
2. 恒等式：日报里的"净充值 = 充值 − 提现"等，必须与直接从原始表汇总的结果一致。
3. test_retention_hand_example：手工造 5 个用户的迷你库，留存值是笔算出来的。
"""
import re
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from config import ROOT
from src.simulate.generate import write_outputs
from src.warehouse.build_warehouse import build_warehouse
from src.warehouse.run_sql import run_all_sql, run_sql_file

SQL_DIR = ROOT / "sql"


@pytest.fixture(scope="module")
def wh(small_data, tmp_path_factory):
    root = tmp_path_factory.mktemp("sqlwh")
    write_outputs(small_data, root / "raw", root / "ground_truth")
    return build_warehouse(root / "raw", root / "ground_truth", root / "warehouse.duckdb",
                           sample_dir=root / "sample")   # 别写进仓库里的 data/sample


def q(db, sql):
    with duckdb.connect(str(db), read_only=True) as con:
        return con.execute(sql).df()


def test_sql_files_exist_and_are_documented():
    files = sorted(SQL_DIR.glob("*.sql"))
    assert 12 <= len(files) <= 15
    for f in files:
        text = f.read_text(encoding="utf-8")
        for key in ("业务问题", "SQL 知识点", "结果怎么读"):
            assert key in text, f"{f.name} 头部缺少「{key}」"
        # 标准答案只给评估用：SQL 里不能出现 gt 这个 schema
        assert not re.search(r"\bgt\s*\.", text, re.I), f"{f.name} 读了 gt schema"


def test_every_sql_runs(wh, tmp_path):
    paths = run_all_sql(wh, SQL_DIR, tmp_path)
    assert len(paths) == len(list(SQL_DIR.glob("*.sql")))
    for p in paths:
        assert p.name.startswith("sql_") and p.suffix == ".csv"
        df = pd.read_csv(p)
        assert len(df) > 0, f"{p.name} 结果为空"


def test_ggr_like_identities(wh):
    """日报里的净充值、净手续费、DAU 必须与直接从原始表汇总的结果相等。"""
    d = run_sql_file(wh, SQL_DIR / "02_daily_kpi.sql")
    direct = q(wh, """
        SELECT SUM(CASE WHEN tx_type='deposit' THEN amount_usd WHEN tx_type='withdraw' THEN -amount_usd ELSE 0 END) AS nd,
               SUM(fee_usd - coupon_discount_usd) AS nf
        FROM transactions WHERE status='success'""").iloc[0]
    assert d["net_deposit_usd"].sum() == pytest.approx(direct["nd"], abs=1.0)
    assert d["net_fee_revenue_usd"].sum() == pytest.approx(direct["nf"], abs=1.0)
    assert (d["net_deposit_usd"] - (d["deposit_usd"] - d["withdraw_usd"])).abs().max() < 0.02
    dau = q(wh, "SELECT COUNT(*) n FROM (SELECT DISTINCT user_id, CAST(event_ts AS DATE) FROM events WHERE event_name='app_open')")
    assert d["dau"].sum() == dau["n"][0]
    reg = q(wh, "SELECT COUNT(*) n FROM users WHERE is_registered").iloc[0, 0]
    assert d["new_registered"].sum() == reg


def test_funnel_is_strictly_ordered_and_monotone(wh):
    f = run_sql_file(wh, SQL_DIR / "14_activation_funnel.sql")
    assert f["users"].is_monotonic_decreasing
    # 第一步 = 7 天窗口已观察满的所有开始注册者（含放弃者），晚于截止前 7 天的人被排除（右删失）
    n = q(wh, """SELECT COUNT(*) FROM users
                 WHERE register_ts + INTERVAL 7 DAY <= (SELECT MAX(event_ts) FROM events)""").iloc[0, 0]
    assert f["users"].iloc[0] == n
    assert n < q(wh, "SELECT COUNT(*) FROM users").iloc[0, 0]


def test_channel_table_adds_up(wh):
    c = run_sql_file(wh, SQL_DIR / "11_channel_quality.sql")
    reg = q(wh, "SELECT COUNT(*) FROM users WHERE is_registered").iloc[0, 0]
    assert c["registered_users"].sum() == reg
    organic = c[c["channel"] == "organic"].iloc[0]
    assert organic["cac_per_registered_usd"] == 0


def test_consecutive_days_and_nth_tx(wh):
    n = run_sql_file(wh, SQL_DIR / "12_nth_transaction.sql")
    assert (n["tx_seq"] >= 1).all()
    c = run_sql_file(wh, SQL_DIR / "13_consecutive_active_days.sql")
    assert c["max_streak_days"].min() >= 1


def _mini_db(path):
    con = duckdb.connect(str(path))
    con.execute("""CREATE TABLE users (user_id BIGINT, register_ts TIMESTAMP, register_complete_ts TIMESTAMP,
                   is_registered BOOLEAN, channel VARCHAR, signup_method VARCHAR, device_os VARCHAR,
                   country_tier VARCHAR, app_version_at_signup VARCHAR, acquisition_cost_usd DOUBLE)""")
    con.execute("""CREATE TABLE events (event_id BIGINT, user_id BIGINT, event_ts TIMESTAMP, event_name VARCHAR,
                   app_version VARCHAR, device_os VARCHAR, session_id BIGINT, error_code VARCHAR)""")
    users = [  # 5 个人：A B C 注册；D 放弃注册（必须被排除）；E 较晚注册（D7 以后观察不满）
        (1, "2026-01-01 10:00:00", True), (2, "2026-01-01 11:00:00", True), (3, "2026-01-02 09:00:00", True),
        (4, "2026-01-01 12:00:00", False), (5, "2026-02-03 09:00:00", True)]
    for uid, ts, ok in users:
        con.execute("INSERT INTO users VALUES (?,?,?,?, 'organic','email','iOS','T1','3.0.0',0)",
                    [uid, ts, ts if ok else None, ok])
    opens = {1: ["2026-01-01", "2026-01-02", "2026-01-08"],        # A: D0 D1 D7
             2: ["2026-01-01"],                                    # B: 只有 D0
             3: ["2026-01-02", "2026-01-03", "2026-02-05"],        # C: D0 D1，另有 2/5 把数据截止日推到 2/5
             4: ["2026-01-01", "2026-01-02"],                      # D: 放弃者，即使活跃也不能计入
             5: ["2026-02-03", "2026-02-04"]}                      # E: D0 D1，截止 2/5 还看不到 D7
    i = 0
    for uid, days in opens.items():
        for d in days:
            i += 1
            con.execute("INSERT INTO events VALUES (?,?,?, 'app_open','3.0.0','iOS',?,NULL)",
                        [i, uid, f"{d} 12:00:00", i])
    con.close()


def test_retention_hand_example(tmp_path):
    """手算：第 2025-12-29 周队列 = {A,B,C}（D 未注册被排除）。
    D1 = A、C 活跃 → 2/3；D7 = 仅 A → 1/3；D14 = 0；D30 = 0（截止 2/5，1/1 与 1/2 的 D30 都已观察满）。
    第 2026-02-02 周队列 = {E}：D1 = 1/1；D7/D14/D30 观察不满 → 空值。"""
    db = tmp_path / "mini.duckdb"
    _mini_db(db)
    r = run_sql_file(db, SQL_DIR / "07_cohort_retention.sql").set_index("cohort_week")
    w1 = r.loc["2025-12-29"]
    assert w1["cohort_size"] == 3
    assert w1["d1_retention"] == pytest.approx(2 / 3, abs=1e-3)
    assert w1["d7_retention"] == pytest.approx(1 / 3, abs=1e-3)
    assert w1["d14_retention"] == 0 and w1["d30_retention"] == 0
    w2 = r.loc["2026-02-02"]
    assert w2["cohort_size"] == 1 and w2["d1_retention"] == 1.0
    assert pd.isna(w2["d7_retention"]) and pd.isna(w2["d30_retention"])
    assert r.loc["ALL", "cohort_size"] == 4


def test_signup_monitor_alerts_on_incident_not_before(wh):
    """GT2 事故监控：用不会被事故污染的滞后基线，Android/phone 在事故窗口内应大部分天数告警，之前的正常期不应告警。
    （小库样本少，所以用手造的数据验证逻辑，容忍几天漏报。）"""
    import datetime as dt
    import numpy as np
    db = wh.parent / "monitor.duckdb"
    con = duckdb.connect(str(db))
    con.execute("""CREATE TABLE users (user_id BIGINT, register_ts TIMESTAMP, register_complete_ts TIMESTAMP,
                   is_registered BOOLEAN, channel VARCHAR, signup_method VARCHAR, device_os VARCHAR,
                   country_tier VARCHAR, app_version_at_signup VARCHAR, acquisition_cost_usd DOUBLE)""")
    con.execute("""CREATE TABLE events (event_id BIGINT, user_id BIGINT, event_ts TIMESTAMP, event_name VARCHAR,
                   app_version VARCHAR, device_os VARCHAR, session_id BIGINT, error_code VARCHAR)""")
    rng = np.random.default_rng(0)
    uid, start = 1, dt.datetime(2026, 1, 1, 12)
    for day in range(100):
        ts = start + dt.timedelta(days=day)
        incident = 70 <= day <= 80                     # 事故 11 天：完成率从 90% 掉到 55%
        for os_, method in [("Android", "phone"), ("iOS", "email")]:
            p = 0.55 if (incident and os_ == "Android" and method == "phone") else 0.90
            for _ in range(80):
                ok = bool(rng.random() < p)
                con.execute("INSERT INTO users VALUES (?,?,?,?, 'organic',?,?,'T1','3.0.0',0)",
                            [uid, ts, ts if ok else None, ok, method, os_])
                uid += 1
    con.close()
    d = run_sql_file(db, SQL_DIR / "10_daily_signup_monitor.sql")
    a = d[d["segment"] == "Android / phone"].set_index("signup_date")
    inc = a.loc[pd.Timestamp("2026-01-01") + pd.Timedelta(days=70): pd.Timestamp("2026-01-01") + pd.Timedelta(days=80)]
    assert inc["alert"].sum() >= 8                      # 11 天里至少 8 天告警（容忍随机波动）
    pre = a.loc[: pd.Timestamp("2026-01-01") + pd.Timedelta(days=69)]
    assert pre["alert"].sum() == 0
    assert d[d["segment"] == "iOS / email"]["alert"].sum() == 0
