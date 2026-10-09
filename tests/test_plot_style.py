"""中文字体回退测试：至少找到一个可用的 CJK 字体，否则给出明确警告；负号不能变成方框。"""
import warnings

import matplotlib
import matplotlib.pyplot as plt

matplotlib.use("Agg")

from src.common import plot_style


def test_cjk_font_found():
    font = plot_style.find_cjk_font()
    assert font in plot_style.CJK_FONT_FALLBACK, "本机没有任何回退列表里的中文字体"


def test_apply_style_sets_fallback_and_minus():
    plot_style.apply_style()
    assert plt.rcParams["axes.unicode_minus"] is False
    families = plt.rcParams["font.sans-serif"]
    assert families[: len(plot_style.CJK_FONT_FALLBACK)] == plot_style.CJK_FONT_FALLBACK


def test_warns_when_no_cjk_font(monkeypatch):
    monkeypatch.setattr(plot_style, "CJK_FONT_FALLBACK", ["No Such Font A", "No Such Font B"])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert plot_style.find_cjk_font() is None
    assert any("中文字体" in str(w.message) for w in caught)
