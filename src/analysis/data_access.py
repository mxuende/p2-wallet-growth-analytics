"""分析层的公共小工具：连接仓库、保存结果表、取数据截止日。

背景：五个专题分析都要"连仓库 → 查数 → 存 CSV"。把这三件事统一在这里：
- 一律只读连接仓库（分析不允许改数据）；
- 结果表统一 UTF-8、固定小数位、不写行号，重跑时逐字节一致（结果可复现、git diff 干净）；
- 数据截止日从数据里取（不写死 6-30），"右删失"的判断都以它为准。
"""
from pathlib import Path

import duckdb
import pandas as pd

from config import TABLES_DIR, WAREHOUSE_PATH


def connect(db_path=WAREHOUSE_PATH):
    """只读连接仓库；仓库不存在时给出明确的修复提示，而不是一句难懂的报错。"""
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(
            f"找不到 {db_path}。请先运行：python -m src.simulate.generate && "
            "python -m src.warehouse.build_warehouse && python -m src.warehouse.run_sql")
    return duckdb.connect(str(db_path), read_only=True)


def query(con, sql, params=None):
    """执行一条 SQL，返回 DataFrame。params 用 $name 占位，避免把值拼进 SQL 字符串。"""
    return con.execute(sql, params or {}).df()


def last_day(con):
    """数据的最后一个观察日（UTC 日期）。窗口超过这一天的人要剔除（右删失）。"""
    return pd.Timestamp(con.execute("SELECT MAX(CAST(event_ts AS DATE)) FROM events").fetchone()[0])


def save_table(df, filename, tables_dir=TABLES_DIR, decimals=6):
    """把结果表存到 outputs/tables/，返回**未四舍五入**的原表（notebook 显示和写结论都用它）。

    为什么这样分工：只在"最后显示"时四舍五入一次。如果先把 5.31499 存成 5.3150，再格式化成两位小数，
    就会变成 5.32（两次四舍五入）。所以 CSV 保留 6 位小数（足够 key_numbers 和报告再四舍五入一次），
    notebook 里的数字直接从原表格式化。
    p 值常是 0.00000208 这种极小数，按小数位四舍五入会变成 0，所以 p 值类的列改为保留 4 位有效数字。
    """
    out = df.copy()
    floats = out.select_dtypes("float").columns
    p_cols = [c for c in floats if c.endswith("p_value") or c.startswith("p_holm")]
    out[p_cols] = out[p_cols].apply(lambda col: col.map(lambda v: float(f"{v:.4g}")))
    plain = [c for c in floats if c not in p_cols]
    out[plain] = out[plain].round(decimals)
    tables_dir = Path(tables_dir)
    tables_dir.mkdir(parents=True, exist_ok=True)
    out.to_csv(tables_dir / filename, index=False, encoding="utf-8")
    return df


SO_WHAT_COLUMNS = ["发现", "证据", "建议", "预期影响", "局限"]


def so_what_table(rows, filename, tables_dir=TABLES_DIR):
    """每个 notebook 最后的「所以呢」结论表：发现 → 证据 → 建议 → 预期影响 → 局限。

    rows 里的数字由 notebook 用 f-string 从结果表里取，不手写；同时存成 CSV 给报告引用。
    返回 Markdown 字符串，notebook 里用 display(Markdown(...)) 显示。
    """
    table = pd.DataFrame(rows, columns=SO_WHAT_COLUMNS)
    save_table(table, filename, tables_dir)
    lines = ["| " + " | ".join(SO_WHAT_COLUMNS) + " |", "|" + "---|" * len(SO_WHAT_COLUMNS)]
    lines += ["| " + " | ".join(str(v).replace("|", "/") for v in r) + " |" for r in table.itertuples(index=False)]
    return "\n".join(lines)
