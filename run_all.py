"""一键重跑整个项目：模拟数据 → DuckDB 仓库 → SQL → 五个专题 notebook → 看板 → Excel → 报告和 README。

背景：
    作品集要经得起"在我电脑上能跑吗？"的检验。这个脚本从零生成所有产物，而且重复运行结果逐字节相同
    （固定随机种子 SEED = 2026、notebook 不记录运行时间、Excel 固定文件时间戳、文本统一 LF 换行），
    所以 git 里看到的就是脚本跑出来的，没有手工改过的结果。

用法（Windows / macOS / Linux 相同，在仓库根目录）：
    pip install -r requirements.txt
    python run_all.py               # 全部重跑
    python run_all.py --with-tests  # 跑完再执行 pytest
"""
import argparse
import os
import runpy
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402  （要先把仓库根目录加入 import 路径）

NOTEBOOK_DIR = ROOT / "notebooks"
BUILDER_DIR = ROOT / "tools" / "build_notebooks"
# notebook 之间有依赖（04 读 01 的流失定义，05 读 02 的渠道 CAC），key_numbers 也按顺序写入，所以必须 01 → 05
# 由生成器推出 notebook 清单（不 glob 现有 .ipynb：干净目录里还没有 notebook 时也能找全）
BUILDERS = sorted(BUILDER_DIR.glob("build_0*.py"))
NOTEBOOKS = [NOTEBOOK_DIR / (b.stem.replace("build_", "", 1) + ".ipynb") for b in BUILDERS]


def nbconvert_command(path):
    """原地执行 notebook。record_timing=False：不把运行时间写进文件，重跑后 git 里没有无意义的改动。"""
    return [sys.executable, "-m", "nbconvert", "--to", "notebook", "--execute", "--inplace",
            "--ExecutePreprocessor.record_timing=False", "--ExecutePreprocessor.timeout=1800", str(path)]


def _env():
    """子进程统一用 UTF-8（Windows 默认是 GBK，中文输出会乱码或报错）。"""
    return dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")


def simulate():
    from src.simulate.generate import generate, write_outputs

    write_outputs(generate())


def warehouse():
    from src.warehouse.build_warehouse import build_warehouse

    build_warehouse()


def sql():
    from src.warehouse.run_sql import run_all_sql

    run_all_sql(config.WAREHOUSE_PATH, ROOT / "sql", config.TABLES_DIR)


def notebooks():
    """先用 tools/build_notebooks/ 重新生成 notebook 源码（保证 notebook = 生成器），再按 01 → 05 依次执行。"""
    sys.path.insert(0, str(BUILDER_DIR))            # build_*.py 要 import 同目录的 common
    for builder in BUILDERS:
        runpy.run_path(str(builder), run_name="__main__")
    if len(NOTEBOOKS) != 5 or not all(p.exists() for p in NOTEBOOKS):
        raise SystemExit(f"notebook 生成不完整：{[p.name for p in NOTEBOOKS]}")
    for path in NOTEBOOKS:
        start = time.perf_counter()
        done = subprocess.run(nbconvert_command(path), cwd=ROOT, env=_env(), capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        if done.returncode:                           # 失败时才打印 nbconvert 的输出（成功时它很啰嗦）
            print(done.stdout[-3000:], done.stderr[-3000:], sep="\n")
            raise SystemExit(f"notebook 执行失败：{path.name}")
        print(f"    {path.name}（{time.perf_counter() - start:.0f} 秒）", flush=True)


def inputs():
    from src.analysis.deliverable_inputs import build_deliverable_inputs

    build_deliverable_inputs()


def dashboard():
    from src.dashboard.build_dashboard import write_dashboard

    print("    →", write_dashboard().relative_to(ROOT))


def excel():
    from src.excel.build_excel import build_excel

    result = build_excel()
    print(f"    Excel 公式 vs Python：{result['n_consistent']}/{result['n_checks']} 项一致", flush=True)


def docs():
    from src.report.render_docs import render_all

    for path in render_all():
        print("    →", Path(path).relative_to(ROOT))


def screenshot():
    """可选：用 Playwright 给看板截一张浅色首屏图（outputs/figures/dashboard.png，README 引用）。
    没装 Node.js / playwright / chromium 时直接跳过，不影响其他产物；测试不依赖这一步。"""
    import shutil

    node = shutil.which("node")
    if not node:
        print("    跳过：没有找到 node", flush=True)
        return
    done = subprocess.run([node, str(ROOT / "tools" / "screenshot_dashboard.js")], cwd=ROOT, env=_env(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        print("    跳过：playwright 不可用（" + (done.stderr.strip().splitlines() or ["未知错误"])[0][:120] + "）", flush=True)
    else:
        print("    → outputs/figures/dashboard.png", flush=True)


STEPS = [
    ("simulate", simulate, "模拟数据（data/raw/、data/ground_truth/）"),
    ("warehouse", warehouse, "建 DuckDB 仓库（data/warehouse.duckdb + data/sample/）"),
    ("sql", sql, "执行 sql/ 下全部查询（outputs/tables/sql_*.csv）"),
    ("notebooks", notebooks, "生成并按 01 → 05 执行五个专题 notebook"),
    ("inputs", inputs, "看板 KPI 与 Excel 输入（写入 key_numbers.csv）"),
    ("dashboard", dashboard, "生成单文件看板 dashboard/index.html"),
    ("excel", excel, "生成 Excel 增长模型 excel/增长模型.xlsx"),
    ("docs", docs, "按 key_numbers.csv 生成报告和 README"),
]


def main(argv=None):
    parser = argparse.ArgumentParser(description="一键重跑：模拟 → 仓库 → SQL → notebook → 看板 → Excel → 报告/README")
    parser.add_argument("--with-tests", action="store_true", help="最后运行 pytest")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")       # 老式 Windows 终端打不出的字符用 ? 代替，不报错

    start = time.perf_counter()
    # key_numbers.csv 由各步骤追加写入：先删掉，保证行顺序只取决于运行顺序（从零重跑结果逐字节相同）
    config.KEY_NUMBERS_PATH.unlink(missing_ok=True)
    for i, (name, func, label) in enumerate(STEPS, start=1):
        t0 = time.perf_counter()
        print(f"▶ {i}/{len(STEPS)} {label} ...", flush=True)
        func()
        print(f"  完成（{time.perf_counter() - t0:.1f} 秒）", flush=True)
    print("▶ 可选：看板截图（需要 Node.js + playwright，缺则跳过）...", flush=True)
    screenshot()
    if args.with_tests:
        subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, env=_env(), check=True)
    print(f"全部完成，用时 {time.perf_counter() - start:.0f} 秒。")


if __name__ == "__main__":
    main()
