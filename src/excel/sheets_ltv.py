"""工作表「渠道LTV回本」：每个渠道的 CAC、活跃率曲线、每活跃用户净手续费 → 累计 LTV → 第几个月回本。

背景：
    市场同事最常问两句话："这个渠道多久回本？" "如果留存再好一点呢？"
    这张表把 notebook 02 的 LTV90/CAC 拆成"每个月的活跃率 × 每个活跃用户贡献的净手续费"，再往后外推到 12 个月。
    黄色格子（CAC、前 3 个月活跃率、前 3 个月每活跃用户净手续费、月衰减）都可以改，其他格子都是公式，自动重算。

口径提醒（也写在表里）：
    - 前 3 个月 = 实测（90 天 cohort，04-02 及以前注册的人）；第 4 个月起 = 外推假设：
      活跃率每月乘一个衰减系数（默认 = 第 3 月 ÷ 第 2 月），每活跃用户净手续费保持第 3 个月的水平；
    - LTV 只算净手续费（fee − 券抵扣），不含利息等其他收入；这是"平均"回报，不是"再多投 1 美元"的边际回报。

每个关键格子的位置登记在 cells 字典（名称 → (工作表, 坐标)），交叉校验页和测试都按名称找格子。
"""
from openpyxl.utils import get_column_letter

from src.excel import style as S
from src.excel.models import HORIZON_MONTHS, NOT_PAID_BACK

LTV = "渠道LTV回本"
FIRST = 6                    # 第一个渠道所在的行（输入区）
NO_PAYBACK = 99              # 回本辅助行："这个月还没回本"记成 99（比任何月份都大，MIN 时不会被选中）


def _col(month):
    """第 month 个月在曲线区的列：第 1 个月 = B 列。"""
    return get_column_letter(1 + month)


def _register(cells, **names):
    for name, coord in names.items():
        cells[name] = (LTV, coord)


def _block(ws, top, title, channels, formula_for):
    """一块"渠道 × 12 个月"的公式区：标题行、月份表头行（数字 1~12，公式会引用它）、每个渠道一行。"""
    S.section(ws, top, title)
    S.header(ws, top + 1, ["渠道"])
    for m in range(1, HORIZON_MONTHS + 1):
        S.put(ws, f"{_col(m)}{top + 1}", m).font = S.Font(bold=True)
        ws[f"{_col(m)}{top + 1}"].fill = S.HEADER_FILL
    for i, (ch, d) in enumerate(channels):
        r = top + 2 + i
        ws[f"A{r}"] = f"=A{FIRST + i}"
        for m in range(1, HORIZON_MONTHS + 1):
            value, fmt = formula_for(i, m, r)
            S.put(ws, f"{_col(m)}{r}", value, fmt)
    return top + 2                               # 第一个渠道的行号


def add_ltv_sheet(wb, cells, inputs):
    ws = wb.create_sheet(LTV)
    channels = list(inputs["ltv"].items())
    n_obs = len(channels[0][1]["ret"])
    last = FIRST + len(channels) - 1
    S.title(ws, "渠道 LTV / CAC 回本模型（Aurora Wallet · 模拟数据）",
            f"黄色 = 输入（默认值来自 outputs/tables/key_numbers.csv）；白色 = 公式。前 {n_obs} 个月是实测，"
            "第 4 个月起是外推假设（见第 3 行）。LTV 只含净手续费，不含其他收入。")
    ws["A3"] = ("外推假设：第 m 个月活跃率 = 第 3 个月活跃率 × 衰减^(m−3)；每活跃用户净手续费保持第 3 个月水平。"
                "衰减留空 = 自动用「第 3 月 ÷ 第 2 月」。外推出来的回本月份只是情景，不是实测。")
    ws["A3"].font = S.Font(color="9C0006")
    S.section(ws, 4, "输入（黄色格子可以改）")
    S.header(ws, 5, ["渠道", "CAC\n（USD/注册用户）", "第 1 月\n活跃率", "第 2 月\n活跃率", "第 3 月\n活跃率",
                     "第 1 月每活跃用户\n净手续费（USD）", "第 2 月每活跃用户\n净手续费（USD）",
                     "第 3 月每活跃用户\n净手续费（USD）", "第 4 月起月衰减\n（留空 = 自动）", "渠道代码"])
    for i, (ch, d) in enumerate(channels):
        r = FIRST + i
        ws[f"A{r}"], ws[f"J{r}"] = d["cn"], ch
        S.put(ws, f"B{r}", d["cac"], S.USD, is_input=True)
        for k in range(n_obs):
            S.put(ws, f"{get_column_letter(3 + k)}{r}", d["ret"][k], S.PCT1, is_input=True)
            S.put(ws, f"{get_column_letter(3 + n_obs + k)}{r}", d["fee"][k], S.USD, is_input=True)
        S.put(ws, f"I{r}", None, "0.000", is_input=True)
        _register(cells, **{f"cac_{ch}": f"B{r}", f"decay_input_{ch}": f"I{r}",
                            **{f"ret_m{k + 1}_{ch}": f"{get_column_letter(3 + k)}{r}" for k in range(n_obs)},
                            **{f"fee_m{k + 1}_{ch}": f"{get_column_letter(3 + n_obs + k)}{r}" for k in range(n_obs)}})
    for ref in (f"C{FIRST}:E{last}", f"I{FIRST}:I{last}"):
        S.probability_validation(ws, ref)

    # 版面：每块 = 标题行 + 月份表头行（数字 1~12，公式会引用）+ 每个渠道一行，块与块之间空一行
    n = len(channels)
    ret_title = last + 3
    fee_title, cum_title, pay_title = (ret_title + k * (n + 3) for k in (1, 2, 3))
    res = pay_title + n + 5                        # 结果区第一行（实际使用的衰减在这里，活跃率曲线要引用它）

    def retention(i, m, r):
        src = FIRST + i
        if m <= n_obs:
            return f"={get_column_letter(2 + m)}{src}", S.PCT1
        return f"=$E{src}*$B{res + i}^({_col(m)}${ret_title + 1}-{n_obs})", S.PCT1

    def fee(i, m, r):
        src = FIRST + i
        return (f"={get_column_letter(2 + n_obs + m)}{src}" if m <= n_obs else f"=$H{src}"), S.USD

    ret_first = _block(ws, ret_title, "① 活跃率曲线：第 m 个月打开过 App 的比例（前 3 个月实测，之后外推）",
                       channels, retention)
    fee_first = _block(ws, fee_title, "② 每活跃用户月净手续费（USD；第 4 个月起 = 第 3 个月水平）", channels, fee)

    def cumulative(i, m, r):
        this = f"{_col(m)}{ret_first + i}*{_col(m)}{fee_first + i}"
        return (f"={this}" if m == 1 else f"={_col(m - 1)}{r}+{this}"), S.USD

    cum_first = _block(ws, cum_title, "③ 累计 LTV（每个注册用户，USD）= Σ 活跃率 × 每活跃用户净手续费",
                       channels, cumulative)
    pay_first = _block(ws, pay_title, f"④ 回本辅助：累计 LTV ≥ CAC 的月份记月份号，否则记 {NO_PAYBACK}",
                       channels, lambda i, m, r: (f"=IF({_col(m)}{cum_first + i}>=$B{FIRST + i},{_col(m)}${pay_title + 1},"
                                                  f"{NO_PAYBACK})", "0"))

    S.section(ws, res - 2, "⑤ 结果（公式自动计算，不要手改）")
    S.header(ws, res - 1, ["渠道", "实际使用的\n月衰减", f"LTV90\n（前 {n_obs} 个月累计）", "LTV90 / CAC",
                           f"{HORIZON_MONTHS} 个月 LTV", f"{HORIZON_MONTHS} 个月\nLTV / CAC", "回本月份", "回本依据"])
    end = _col(HORIZON_MONTHS)
    for i, (ch, d) in enumerate(channels):
        r, src, pay = res + i, FIRST + i, pay_first + i
        ws[f"A{r}"] = f"=A{src}"
        S.put(ws, f"B{r}", f'=IF(I{src}="",IF(D{src}>0,E{src}/D{src},0),I{src})', "0.000")
        S.put(ws, f"C{r}", f"={_col(n_obs)}{cum_first + i}", S.USD)
        S.put(ws, f"D{r}", f'=IF(B{src}>0,C{r}/B{src},"无买量成本")', "0.000")
        S.put(ws, f"E{r}", f"={end}{cum_first + i}", S.USD)
        S.put(ws, f"F{r}", f'=IF(B{src}>0,E{r}/B{src},"无买量成本")', "0.000")
        S.put(ws, f"G{r}", f'=IF(MIN(B{pay}:{end}{pay})={NO_PAYBACK},"{NOT_PAID_BACK}",MIN(B{pay}:{end}{pay}))', "0")
        S.put(ws, f"H{r}", f'=IF(MIN(B{pay}:{end}{pay})<={n_obs},"实测窗口内回本",'
                           f'IF(MIN(B{pay}:{end}{pay})={NO_PAYBACK},"—","外推回本：依赖衰减假设"))')
        _register(cells, **{f"decay_{ch}": f"B{r}", f"ltv90_{ch}": f"C{r}", f"ltv90_cac_{ch}": f"D{r}",
                            f"ltv12_{ch}": f"E{r}", f"ltv12_cac_{ch}": f"F{r}", f"payback_{ch}": f"G{r}"})
    _register(cells, ltv_input_rows=f"A{FIRST}:J{last}", ltv_result_rows=f"A{res}:H{res + len(channels) - 1}")
    S.widths(ws, {"A": 16, "B": 13, "C": 13, "D": 13, "E": 13, "F": 17, "G": 17, "H": 22, "I": 16, "J": 18,
                  **{_col(m): 11 for m in range(9, HORIZON_MONTHS + 1)}})
    ws.row_dimensions[5].height = 46
    ws.row_dimensions[res - 1].height = 32
    ws.freeze_panes = "B6"
