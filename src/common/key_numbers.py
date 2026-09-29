"""关键数字表 outputs/tables/key_numbers.csv 的读写。

背景：
    报告、README、看板、Excel 会反复引用同一批数字（例如"高价值层回流提升 +5.3pp"）。
    如果每个地方各算各的，迟早会不一致。所以规定：所有关键数字只写进这一张表，
    其他地方一律从这里引用——这张表就是"唯一的数字来源"。

列：metric（指标英文名）, value（数值）, unit（单位）, source_file（来自哪张表）, note（中文说明）
多个 notebook 会往同一张表里写数字，所以用"有则原地更新、无则追加"的方式，
重复运行时文件内容和行顺序都保持不变。

本项目多加了一步"按定位取数"（KeySpec + pick_value）：关键数字不是在 notebook 里手抄的，
而是按"来源表 + 行标识 + 列名"从已经保存的 CSV 里读出来的。这样：
1. 数字和来源表必然一致（同一个格子读出来的）；
2. 测试可以按同样的定位再读一遍来核对，而不是"在表里随便找个碰巧相等的格子"。
"""
import re
from dataclasses import dataclass, field

import pandas as pd

from config import KEY_NUMBERS_PATH, ROOT

COLUMNS = ["metric", "value", "unit", "source_file", "note"]


def upsert_key_numbers(rows, path=KEY_NUMBERS_PATH):
    """把 rows（list[dict]，每个 dict 含 COLUMNS 这 5 个键）写入 key_numbers.csv。

    已存在的 metric：原地更新数值（行的位置不变）；新的 metric：追加到最后。
    """
    new = pd.DataFrame(rows, dtype=object)  # object：整数和小数混在一列时，不把整数变成 500.0
    missing = [c for c in COLUMNS if c not in new.columns]
    if missing:
        raise ValueError(f"key_numbers 缺少列：{missing}")
    new = new[COLUMNS]

    records = []
    if path.exists():
        # dtype=str：已有的行按原文读回、原样写出（否则 20 会被 pandas 读成 20.0，重跑后文件就变了）
        # keep_default_na=False：空的 note 读回来仍是空字符串，而不是 NaN
        records = pd.read_csv(path, encoding="utf-8", dtype=str, keep_default_na=False).to_dict("records")
    position = {r["metric"]: i for i, r in enumerate(records)}  # 指标名 → 第几行
    for row in new.to_dict("records"):
        if row["metric"] in position:
            records[position[row["metric"]]] = row  # 已有：原地替换
        else:
            position[row["metric"]] = len(records)
            records.append(row)                     # 新的：追加
    # dtype=object：每个值保持自己的类型（整数写成 500 而不是 500.0）
    table = pd.DataFrame(records, columns=COLUMNS, dtype=object)

    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, index=False, encoding="utf-8")


@dataclass(frozen=True)
class KeySpec:
    """一个关键数字"住在哪里"：source_file 这张表里，满足 where 的那一行的 column 列。"""
    metric: str
    source_file: str            # 相对仓库根目录的路径，例如 outputs/tables/exp_tier_effects.csv
    column: str
    where: dict = field(default_factory=dict)   # 行标识，例如 {"value_tier": "high"}；空 = 表只有一行
    unit: str = ""
    note: str = ""


def pick_value(spec, root=ROOT):
    """按 spec 的定位从 CSV 里取出那一个数；定位不到或定位到多行都直接报错（不能"猜"）。"""
    table = pd.read_csv(root / spec.source_file, encoding="utf-8")
    rows = table
    for col, val in spec.where.items():
        rows = rows[rows[col].astype(str) == str(val)]
    if len(rows) != 1:
        raise ValueError(f"{spec.metric}: 在 {spec.source_file} 中按 {spec.where} 定位到 {len(rows)} 行，应为 1 行")
    value = rows[spec.column].iloc[0]          # 先取列再取行：不会把整行转成 float（500 不会变成 500.0）
    if pd.isna(value):
        raise ValueError(f"{spec.metric}: {spec.source_file} 的 {spec.column} 是空值")
    value = value.item() if hasattr(value, "item") else value   # numpy 数字 → Python 数字
    # 混合列里的整数（如人数 1160.0）写成 1160，报告里不出现多余的 ".0"
    return int(value) if isinstance(value, float) and value.is_integer() else value


def rows_from_specs(specs, root=ROOT):
    """把一组 KeySpec 变成 key_numbers 的行（数值从来源表现读）。"""
    return [{"metric": s.metric, "value": pick_value(s, root), "unit": s.unit,
             "source_file": s.source_file, "note": s.note} for s in specs]


def load_key_values(path=KEY_NUMBERS_PATH):
    """key_numbers.csv → {指标名: 数值}，给报告、看板、Excel 取数用。

    整数保持整数（报告里写成 "4,224" 而不是 "4,224.0"）；日期、版本号这类不是数字的值保持字符串。
    """
    table = pd.read_csv(path, encoding="utf-8", dtype=str, keep_default_na=False)
    values = {}
    for metric, text in zip(table["metric"], table["value"]):
        if re.fullmatch(r"-?\d+", text):
            values[metric] = int(text)
        elif re.fullmatch(r"-?\d+\.\d*(e-?\d+)?|-?\d+e-?\d+", text, flags=re.I):
            values[metric] = float(text)
        else:
            values[metric] = text
    return values
