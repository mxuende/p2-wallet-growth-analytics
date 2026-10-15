"""notebook 生成脚本的公共部分：数据说明、准备工作单元格、写 .ipynb 的小工具。

解决什么问题：5 个专题 notebook 是由 build_*.py 用代码"写"出来的（单元格内容都在脚本里），
这样修改一处文字或一个函数调用，重新生成就能保证 5 个 notebook 的开头、风格、数据说明完全一致，
git diff 也比直接改 .ipynb 的 JSON 好读。生成后再用 nbconvert 执行，输出写回 notebook。
用法见 run_all.py。
"""
from pathlib import Path

import nbformat
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook

ROOT = Path(__file__).resolve().parents[2]          # 仓库根目录（tools/build_notebooks/ 往上两级）

DATA_NOTE = ("> **数据说明**：本 notebook 的数据全部由 `src/simulate/` **模拟生成**（Aurora Wallet 是虚构产品，"
             "参数依据见 `docs/simulation_assumptions.md`，字段见 `docs/data_dictionary.md`）。模拟器预埋了带标准答案的问题，"
             "所以最后能把结论和真值对照。**除「与真值对照」一节外，所有分析只用业务表（`main` schema），不读标准答案。**\n\n"
             "运行前提：已依次运行 `python -m src.simulate.generate`、`python -m src.warehouse.build_warehouse`、"
             "`python -m src.warehouse.run_sql`。")

SETUP = '''import sys
from pathlib import Path

# 在 notebooks/ 目录里运行时，仓库根目录是上一级；把它加入 import 路径
ROOT = Path.cwd().resolve()
if not (ROOT / "config.py").exists():
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

import logging

import pandas as pd
from IPython.display import Image, Markdown, display

import config as C
from src.analysis.data_access import connect, last_day, save_table, so_what_table
from src.common.key_numbers import rows_from_specs, upsert_key_numbers
from src.common.plot_style import apply_style, save_figure

apply_style()
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)   # 字体只有一种字重时的提示，不影响显示
pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 200)
con = connect()                      # 只读连接 data/warehouse.duckdb


def show(fig, filename):
    """存到 outputs/figures/ 并在 notebook 里显示（显示的就是存下来的那个文件）。"""
    display(Image(filename=str(save_figure(fig, filename))))


print("数据截止日：", last_day(con).date())'''


def md(text):
    """Markdown 单元格（去掉首尾空行，源码里可以用三引号自由换行）。"""
    return new_markdown_cell(text.strip("\n"))


def code(text):
    """代码单元格。"""
    return new_code_cell(text.strip("\n"))


def write(cells, filename):
    """写成未执行的 notebook；固定 kernelspec，避免不同机器生成的元数据不同。"""
    nb = new_notebook(cells=cells)
    for i, cell in enumerate(nb.cells):   # nbformat 默认给随机 id；改成按顺序编号，重新生成时 git diff 才干净
        cell.id = f"cell-{i:03d}"
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nb.metadata["language_info"] = {"name": "python"}
    nbformat.write(nb, ROOT / "notebooks" / filename)
