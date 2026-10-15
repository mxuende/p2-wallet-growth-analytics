"""一键重建 5 个专题 notebook：先生成（build_*.py），再按顺序执行并把输出写回。

解决什么问题：notebook 之间有先后依赖（04 读 01 存下的流失定义 k，05 读 02 的渠道 CAC），
关键数字 key_numbers.csv 也是按 notebook 顺序写入的，所以必须按 01 → 05 的顺序执行。
执行时关闭单元格计时（record_timing=False），重跑结果逐字节一致，git diff 只显示真正的变化。

用法（仓库根目录）：
    python tools/build_notebooks/run_all.py            # 生成 + 执行全部
    python tools/build_notebooks/run_all.py --no-exec  # 只生成，不执行
前提：数据和仓库已建好（python -m src.simulate.generate、build_warehouse、run_sql）。
"""
import runpy
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILDERS = sorted(HERE.glob("build_0*.py"))


def main(execute=True):
    sys.path.insert(0, str(HERE))                 # 让 build_*.py 能 import common
    for builder in BUILDERS:
        runpy.run_path(str(builder), run_name="__main__")
        notebook = ROOT / "notebooks" / (builder.stem.replace("build_", "") + ".ipynb")
        print("已生成", notebook.relative_to(ROOT))
        if execute:
            subprocess.run([sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute",
                            "--inplace", "--ExecutePreprocessor.record_timing=False",
                            "--ExecutePreprocessor.timeout=1200", str(notebook)], check=True, cwd=ROOT)
            print("已执行", notebook.relative_to(ROOT))


if __name__ == "__main__":
    main(execute="--no-exec" not in sys.argv)
