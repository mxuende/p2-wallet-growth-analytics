"""批量执行 sql/ 目录下的 SQL，把每个文件的查询结果存成 outputs/tables/sql_XX_<名字>.csv。

背景：SQL 文件是给人读、给人学的；后面的 Python 分析、看板、Excel 都需要这些结果。
这里把"执行 SQL → 存 CSV"做成一个函数，保证文件名和 SQL 文件一一对应（01_xxx.sql → sql_01_xxx.csv），
这样看到一个 CSV 就知道它是哪段 SQL 算出来的。

用法：python -m src.warehouse.run_sql
"""
import argparse
from pathlib import Path

import duckdb
import pandas as pd

from config import OUTPUTS_DIR, ROOT, WAREHOUSE_PATH


def run_sql_file(db_path, sql_file) -> pd.DataFrame:
    """只读方式打开仓库，执行一个 .sql 文件（里面只放一条查询），返回 DataFrame。"""
    sql = Path(sql_file).read_text(encoding="utf-8")
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(sql).df()


def run_all_sql(db_path, sql_dir, out_dir) -> list[Path]:
    """按文件名顺序执行 sql_dir 下所有 .sql，结果写到 out_dir，返回写出的 CSV 路径列表。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for f in sorted(Path(sql_dir).glob("*.sql")):
        df = run_sql_file(db_path, f)
        p = out_dir / f"sql_{f.stem}.csv"
        df.to_csv(p, index=False, encoding="utf-8")   # 固定编码；SQL 里已排序 → 重跑结果逐字节一致
        paths.append(p)
    return paths


def main():
    parser = argparse.ArgumentParser(description="执行全部 SQL 并导出 CSV")
    parser.add_argument("--db", type=Path, default=WAREHOUSE_PATH)
    parser.add_argument("--sql-dir", type=Path, default=ROOT / "sql")
    parser.add_argument("--out-dir", type=Path, default=OUTPUTS_DIR / "tables")
    args = parser.parse_args()
    for p in run_all_sql(args.db, args.sql_dir, args.out_dir):
        print(f"  {p.name}  ({len(pd.read_csv(p))} 行)")


if __name__ == "__main__":
    main()
