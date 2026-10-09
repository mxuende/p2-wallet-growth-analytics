"""测试共用的数据夹具（fixture）。

为什么要有两份数据：
- small_data：2,000 个注册尝试、完整 181 天。几秒就能生成，用来测表结构、主外键、实验设计等"形状"问题。
- full_data：默认参数的全量数据（约 6.6 万个注册尝试）。只有全量才有足够样本检验留存基准和预埋信号，
  所以用到它的测试都标记为 slow。两份数据都在整个测试会话里只生成一次。

small_wh / full_wh：把上面两份数据装进 DuckDB 仓库，给专题分析函数用。
注意：仓库、parquet 全部写在 pytest 的临时目录里，sample_dir=None 表示不导出样例——
测试绝不能覆盖仓库里提交的 data/sample/、outputs/ 等文件。
"""
import pytest

from config import SEED
from src.simulate.generate import generate, write_outputs
from src.warehouse.build_warehouse import build_warehouse


@pytest.fixture(scope="session")
def small_data():
    return generate(n_signups=2_000, seed=SEED)


@pytest.fixture(scope="session")
def full_data():
    return generate(seed=SEED)


def _warehouse(data, root):
    write_outputs(data, root / "raw", root / "ground_truth")
    return build_warehouse(root / "raw", root / "ground_truth", root / "warehouse.duckdb",
                           sample_dir=None)


@pytest.fixture(scope="session")
def small_wh(small_data, tmp_path_factory):
    return _warehouse(small_data, tmp_path_factory.mktemp("small_wh"))


@pytest.fixture(scope="session")
def full_wh(full_data, tmp_path_factory):
    return _warehouse(full_data, tmp_path_factory.mktemp("full_wh"))
