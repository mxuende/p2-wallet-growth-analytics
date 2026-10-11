"""专题分析的测试：统计工具对不对、时间切分有没有泄漏、方法能不能找回预埋的标准答案。

分五类：
1. 统计工具：两比例 z 检验、样本量公式、SRM 检查——与 statsmodels / scipy / 手算结果一致。
2. 流失定义 k：在"答案已知"的合成曲线上，规则能选出预期的 k。
3. 流失模型的时间切分：特征只用快照之前的数据（删掉快照之后的数据，特征必须一模一样）。
4. 与真值对照（test_gt_recovery_*，全量数据，slow）：GT2 检出日期、实验分层效应、流失模型 AUC 等。
   只有这一类测试（和 src/analysis/gt_eval.py）可以读 gt schema。
5. 工程约束：同一种子结果一致；key_numbers 每个数都能按"行 + 列"在来源表里找到；分析代码不偷看答案。
"""
import json
import re
import shutil

import duckdb
import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.stats.power import NormalIndPower
from statsmodels.stats.proportion import (confint_proportions_2indep, proportion_effectsize,
                                          proportions_ztest)

from config import (CHURN_RETURN_THRESHOLD, CHURN_TEST_SNAPSHOT, CHURN_TRAIN_SNAPSHOTS,
                    KEY_NUMBERS_PATH, ROOT, SEED)
from src.analysis import activation, channel_quality, churn_model, experiment, gt_eval
from src.analysis import experiment_stats as XS
from src.analysis import incident_drilldown as ID
from src.analysis import incident_response as IR
from src.analysis import market_shock
from src.analysis.churn_features import check_time_split, snapshot_features
from src.analysis.deliverable_specs import DELIVERABLE_SPECS
from src.analysis.key_number_specs import ALL_SPECS
from src.analysis.retention import choose_churn_k, knee_k
from src.common.key_numbers import pick_value, upsert_key_numbers
from src.warehouse.run_sql import run_sql_file

SQL_DIR = ROOT / "sql"


def connect(db):
    return duckdb.connect(str(db), read_only=True)


# ============================== 1. 统计工具 ==============================

def test_two_prop_ztest_known_values():
    # 手算：p_t=60/200=0.30，p_c=40/200=0.20，合并比例 p̄=0.25，
    # 检验用合并标准误 SE0=sqrt(0.25×0.75×(1/200+1/200))=sqrt(0.001875)=0.043301 → z=0.10/0.043301=2.3094
    r = XS.two_prop_ztest(60, 200, 40, 200)
    assert r["diff"] == pytest.approx(0.10)
    assert r["se_pooled"] == pytest.approx(0.043301, abs=1e-6)
    assert r["z"] == pytest.approx(2.3094, abs=1e-4)
    z_sm, p_sm = proportions_ztest([60, 40], [200, 200])
    assert r["z"] == pytest.approx(z_sm) and r["p_value"] == pytest.approx(p_sm)
    # 置信区间用不合并的标准误（Wald），与 statsmodels 一致
    lo, hi = confint_proportions_2indep(60, 200, 40, 200, method="wald", compare="diff")
    assert (r["ci_low"], r["ci_high"]) == pytest.approx((lo, hi))
    # 实验规模的数字：效应为 0 时 p 值应接近 1
    r0 = XS.two_prop_ztest(500, 10_000, 500, 10_000)
    assert r0["z"] == 0 and r0["p_value"] == pytest.approx(1.0)


def test_sample_size_formula():
    # 教科书例题（Fleiss，无连续性校正）：p1=10% → p2=15%，双侧 α=0.05，功效 80%
    # n = [1.95996·sqrt(2·0.125·0.875) + 0.84162·sqrt(0.09+0.1275)]² / 0.05² = 685.6 → 每组 686 人
    assert XS.sample_size_two_prop(0.10, 0.15) == 686
    # statsmodels 用 Cohen's h（反正弦变换）近似，结果略有不同，但应在 2% 以内
    n_sm = NormalIndPower().solve_power(proportion_effectsize(0.15, 0.10), alpha=0.05, power=0.8)
    assert abs(686 - n_sm) / n_sm < 0.02
    # 反过来：每组 686 人时能检测到的最小提升 ≈ 5pp
    assert XS.mde_two_prop(0.10, 686) == pytest.approx(0.05, abs=5e-4)


def test_srm_chisq_matches_scipy():
    r = XS.srm_test(11_470, 11_331)
    chi2, p = stats.chisquare([11_470, 11_331])
    assert r["chi2"] == pytest.approx(chi2) and r["p_value"] == pytest.approx(p)
    assert XS.srm_test(5_600, 5_000)["p_value"] < 0.001   # 明显不是 50/50 → 要报警


# ============================== 2. 流失定义 k ==============================

def test_churn_k_from_return_curve():
    k = np.arange(1, 61)
    # 合成曲线 p(k)=0.9/sqrt(k)：p<0.20 ⟺ sqrt(k)>4.5 ⟺ k>20.25 → 最小的整数 k=21
    smooth = pd.DataFrame({"inactive_days_k": k, "p_return_14d": 0.9 / np.sqrt(k)})
    assert choose_churn_k(smooth, threshold=0.20) == 21
    # 有清晰拐点的曲线：前 10 天从 0.8 直线降到 0.2，之后几乎不动 → 拐点在 k=10
    sharp = pd.DataFrame({"inactive_days_k": k,
                          "p_return_14d": np.where(k <= 10, 0.8 - 0.6 * (k - 1) / 9, 0.2 - 0.001 * (k - 10))})
    assert knee_k(sharp, k_max=60) == 10
    with pytest.raises(ValueError):          # 曲线从未低于阈值 → 不能硬选一个 k
        choose_churn_k(smooth, threshold=0.01)


# ============================== 3. 时间切分不泄漏 ==============================

FEATURE_ONLY = ["user_id", "snapshot", "label_start", "label_end", "churned"]


def test_time_split_no_leakage(small_wh, tmp_path):
    snap, k = "2026-04-01", 19
    with connect(small_wh) as con:
        f = snapshot_features(con, snap, label_days=k)
    assert len(f) > 50
    # (1) 训练集里每一行特征用到的最晚时间 < 标签窗口的开始
    assert f["max_input_ts"].max() < f["label_start"].min()
    assert (f["label_start"] == pd.Timestamp(snap)).all()
    assert (f["label_end"] == pd.Timestamp(snap) + pd.Timedelta(days=k)).all()
    # (2) 删掉快照之后的全部数据，特征必须一模一样（只有标签会变）——这才是"没有用到未来"的硬证据
    cut = tmp_path / "cut.duckdb"
    shutil.copy(small_wh, cut)
    with duckdb.connect(str(cut)) as con:
        con.execute("DELETE FROM events WHERE event_ts >= ?", [snap])
        con.execute("DELETE FROM transactions WHERE tx_ts >= ?", [snap])
        con.execute("DELETE FROM balance_daily WHERE date >= CAST(? AS DATE)", [snap])
        con.execute("DELETE FROM users WHERE register_ts >= ?", [snap])
    with connect(cut) as con:
        g = snapshot_features(con, snap, label_days=k)
    cols = [c for c in f.columns if c not in FEATURE_ONLY]
    pd.testing.assert_frame_equal(f[["user_id"] + cols].reset_index(drop=True),
                                  g[["user_id"] + cols].reset_index(drop=True))
    # (3) 训练快照的标签窗口必须在测试快照之前结束；测试快照的标签窗口必须在数据截止日之前结束
    check_time_split(CHURN_TRAIN_SNAPSHOTS, CHURN_TEST_SNAPSHOT, k, last_day="2026-06-30")
    with pytest.raises(ValueError):
        check_time_split(["2026-05-20"], "2026-06-01", k, last_day="2026-06-30")
    with pytest.raises(ValueError):
        check_time_split(["2026-04-01"], "2026-06-20", k, last_day="2026-06-30")


def test_churn_test_set_excludes_experiment_participants(small_wh):
    """测试快照在召回实验之后：参与者的流失被推送 + 券改变了，要能从测试集剔除；训练集不受影响。"""
    with connect(small_wh) as con:
        participants = con.execute("SELECT user_id FROM exp_assignment").df()["user_id"]
        full = churn_model.run_churn_pipeline(con, CHURN_TRAIN_SNAPSHOTS, CHURN_TEST_SNAPSHOT, 19, SEED)
        res = churn_model.run_churn_pipeline(con, CHURN_TRAIN_SNAPSHOTS, CHURN_TEST_SNAPSHOT, 19, SEED,
                                             exclude_test_users=participants)
    overlap = full["test"]["user_id"].isin(participants)
    assert overlap.any()                       # 测试快照里确实有参与者，否则这个测试没有意义
    assert not res["test"]["user_id"].isin(participants).any()
    assert len(res["test"]) == (~overlap).sum() == len(res["pred"])
    pd.testing.assert_frame_equal(res["train"], full["train"])


# ============================== 4. 与真值对照（全量数据） ==============================

@pytest.mark.slow
def test_gt_recovery_incident(full_wh):
    """GT2：检出日期与真实发布日期相差 ≤ 1 天；下钻找到的系统/注册方式/版本/漏斗步骤/错误码与真值一致。"""
    with connect(full_wh) as con:
        daily = ID.daily_signup_cohorts(con)
        inc = ID.detect_incident(daily)
        rc = ID.root_cause(con, daily, inc)
        truth = gt_eval.incident_truth(con, "GT2")
    assert abs((inc["start"] - truth["start_ts"].normalize()).days) <= 1
    assert abs((inc["end"] - truth["end_ts"].normalize()).days) <= 1
    for key in ("device_os", "signup_method", "app_version", "funnel_step", "error_code"):
        assert rc[key] == truth[key], key


@pytest.mark.slow
def test_gt_recovery_experiment(full_wh):
    """GT5：每个价值层的真实提升都落在我们估计的 95% 置信区间里。"""
    with connect(full_wh) as con:
        eff = experiment.tier_effects(experiment.user_outcomes(con))
        cmp = gt_eval.experiment_compare(con, eff)
    assert len(cmp) == 3 and cmp["true_in_ci"].all(), cmp


@pytest.mark.slow
def test_gt_recovery_churn_model(full_wh):
    """GT4：按时间切分训练，测试快照上 AUC > 0.70（逻辑回归和梯度提升树都要达到）。"""
    with connect(full_wh) as con:
        k = choose_churn_k(run_sql_file(full_wh, SQL_DIR / "08_return_curve.sql"), CHURN_RETURN_THRESHOLD)
        res = churn_model.run_churn_pipeline(con, CHURN_TRAIN_SNAPSHOTS, CHURN_TEST_SNAPSHOT, k, SEED)
    assert set(res["metrics"]["model"]) == {"logistic", "hist_gbdt"}
    assert (res["metrics"]["auc"] > 0.70).all(), res["metrics"]


@pytest.mark.slow
def test_gt_recovery_channel_activation_market(full_wh):
    """GT3 渠道回报率、GT1 直接差距、GT6 大跌周：分析结果与标准答案一致。"""
    with connect(full_wh) as con:
        ltv = channel_quality.channel_ltv_cac(con)
        ch = gt_eval.channel_compare(con, ltv)
        act = activation.activation_dataset(con)
        est = activation.aha_estimates(act)
        aha = gt_eval.aha_compare(con, est)
        win = market_shock.shock_window(con)
        gt6 = gt_eval.incident_truth(con, "GT6")
        seg = market_shock.segment_change(con, win)
    # GT3：LTV90/CAC 与真值相差 < 0.1，且回报最差的渠道相同
    assert (ch["abs_error"] < 0.1).all(), ch
    assert ch.loc[ch["estimate"].idxmin(), "channel"] == ch.loc[ch["truth"].idxmin(), "channel"]
    # GT1：直接差距与真值一致；控制混杂后的估计更接近真实因果效应，但仍高于它（残余选择偏差）
    naive = aha.set_index("quantity").loc["naive_gap_pp"]
    assert naive["estimate"] == pytest.approx(naive["truth"], abs=0.5)
    adj = aha.set_index("quantity").loc["adjusted_att_pp"]
    assert adj["truth"] < adj["estimate"] < naive["estimate"]
    # GT6：从市场指数找到的大跌周与真值相差 ≤ 1 天；所有分组的活跃都下降（普跌）
    assert abs((win["start"] - gt6["start_ts"].normalize()).days) <= 1
    assert (seg["change_pct"] < 0).all()


def test_incident_avoidable_share_follows_alert_rule():
    """可避免损失必须按告警规则的确认日算：3 个告警日规则第 3 天确认 → 只有之后的天数可避免；
    单日 z ≤ −6 的快速通道第 1 天确认；中间断开超过 1 天要重新计数。"""
    days = pd.date_range("2026-04-08", periods=11)
    mon = pd.DataFrame({"signup_date": days, "alert": True, "z": [-7.0] + [-4.0] * 10})
    losses = pd.Series(10.0, index=days)
    d3 = IR.confirm_date(mon, days[0], days[-1], min_alert_days=3)
    assert d3 == days[2] and IR.avoidable(losses, d3) / losses.sum() == pytest.approx(8 / 11)
    fast = IR.confirm_date(mon, days[0], days[-1], min_alert_days=3, fast_z=-6.0)
    assert fast == days[0] and IR.avoidable(losses, fast) / losses.sum() == pytest.approx(10 / 11)
    gappy = mon.assign(alert=[True, False, False, True, True, True] + [True] * 5, z=-4.0)
    assert IR.confirm_date(gappy, days[0], days[-1], min_alert_days=3) == days[5]     # 断了 2 天 → 从 04-11 重新数
    assert IR.confirm_date(mon.assign(alert=False), days[0], days[-1]) is None


def test_key_number_notes_carry_caveats():
    """报告用 key_numbers 的 note 写报告：限定词必须写在 note 里，且和来源表一致（CI 是否含 0）。"""
    specs = {s.metric: s for s in ALL_SPECS}
    for m, s in specs.items():
        if m.startswith(("exp_roi_", "exp_incr_net_fee_per_treated_")):
            assert "点估计" in s.note and ("CI 含 0" in s.note or "CI 不含 0" in s.note), m
        if m.startswith("exp_launch_"):
            assert "推算" in s.note, m
        if m.startswith("exp_uplift_") and "ci" not in m:
            assert "捆绑" in s.note, m
        if m.startswith("exp_cost_per_incr_returner_"):
            assert "长期价值未经验证" in s.note, m
    econ_path = ROOT / "outputs" / "tables" / "exp_economics_14d.csv"
    if not econ_path.exists():
        pytest.skip("尚未生成 exp_economics_14d.csv（先运行 notebooks）")
    econ = pd.read_csv(econ_path).set_index("value_tier")
    for t in ["high", "mid", "low", "all"]:
        includes_zero = econ.at[t, "incr_net_fee_ci_low"] <= 0 <= econ.at[t, "incr_net_fee_ci_high"]
        note = specs[f"exp_roi_{t}"].note
        assert ("CI 含 0" in note) == includes_zero and ("CI 不含 0" in note) == (not includes_zero), t


# ============================== 5. 工程约束 ==============================

def test_analysis_is_deterministic(small_wh):
    """同一个种子、同一份数据跑两遍：模型指标、置换重要性、实验结果完全一样。"""
    runs = []
    with connect(small_wh) as con:
        for _ in range(2):
            res = churn_model.run_churn_pipeline(con, CHURN_TRAIN_SNAPSHOTS, CHURN_TEST_SNAPSHOT, 19, SEED,
                                                 with_importance=True)
            eff = experiment.tier_effects(experiment.user_outcomes(con))
            runs.append((res["metrics"], res["importance"], eff))
    for a, b in zip(runs[0], runs[1]):
        pd.testing.assert_frame_equal(a, b)


def _row(metric, value, note=""):
    return {"metric": metric, "value": value, "unit": "比例", "source_file": "x.csv", "note": note}


def test_upsert_key_numbers_in_place_and_idempotent(tmp_path):
    path = tmp_path / "key_numbers.csv"
    upsert_key_numbers([_row("a", 1), _row("b", 2.5)], path)
    upsert_key_numbers([_row("a", 10, "更新"), _row("c", 3)], path)
    df = pd.read_csv(path)
    assert list(df.columns) == ["metric", "value", "unit", "source_file", "note"]
    assert list(df["metric"]) == ["a", "b", "c"] and list(df["value"]) == [10, 2.5, 3]
    first = path.read_bytes()
    upsert_key_numbers([_row("a", 10, "更新"), _row("c", 3)], path)
    assert path.read_bytes() == first                    # 重跑不改变文件
    with pytest.raises(ValueError):
        upsert_key_numbers([{"metric": "a", "value": 1}], path)


def test_key_numbers_traceable_by_row_and_column():
    """key_numbers 的每个数，都能按"来源表 + 行标识 + 列名"在 CSV 里找到同一个值（不是"随便哪个格子碰巧相等"）。"""
    if not KEY_NUMBERS_PATH.exists():
        pytest.skip("尚未生成 key_numbers.csv（先运行 notebooks）")
    key = pd.read_csv(KEY_NUMBERS_PATH, encoding="utf-8")
    assert key["metric"].is_unique
    key = key.set_index("metric")
    specs = {s.metric: s for s in ALL_SPECS + DELIVERABLE_SPECS}        # 交付物（看板/Excel/报告）登记的数字同样按行按列核对
    missing = sorted(set(specs) - set(key.index))
    assert missing == [], f"这些关键数字还没写入 key_numbers.csv：{missing}"
    for metric, row in key.iterrows():
        if metric in specs:
            s = specs[metric]
            assert row["source_file"] == s.source_file, metric
            expected = pick_value(s)
            if isinstance(expected, str):                     # 少数是日期（例如首次告警日），按文本比
                assert str(row["value"]) == expected, metric
            else:
                assert float(row["value"]) == pytest.approx(float(expected), rel=1e-12, abs=1e-12), metric
        else:   # 其他任务写入的数字：至少要在来源表的某个格子里出现
            src = pd.read_csv(ROOT / row["source_file"], encoding="utf-8")
            cells = pd.to_numeric(src.stack(), errors="coerce").dropna().to_numpy()
            assert np.isclose(cells, float(row["value"]), rtol=1e-9, atol=1e-9).any(), metric


# 读标准答案的三种途径：仓库里的 gt schema、data/ground_truth/ 下的 parquet（config.GT_DIR）、gt_eval 模块
TRUTH_ACCESS = r"\bgt\s*\.|GT_DIR|ground_truth"
GT_PATTERN = re.compile(TRUTH_ACCESS + r"|gt_eval")


def test_analysis_code_does_not_read_ground_truth():
    """标准答案只能在 gt_eval.py 里读；其他分析模块里出现 gt.xxx 或读 ground_truth 文件就是"偷看答案"。"""
    offenders = [p.name for p in (ROOT / "src" / "analysis").glob("*.py")
                 if p.name != "gt_eval.py" and re.search(TRUTH_ACCESS, p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_notebooks_only_touch_truth_in_final_section():
    """每个 notebook：真值（gt）只在「与真值对照」那一节之后出现；最后一节是「所以呢」结论表；输出已保留。"""
    books = sorted((ROOT / "notebooks").glob("*.ipynb"))
    assert len(books) == 5
    for path in books:
        cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
        src = ["".join(c["source"]) for c in cells]
        # 必须是"## …与真值对照"这样的标题行（开头的数据说明里也提到这几个字，不能算）
        truth_at = next(i for i, (c, s) in enumerate(zip(cells, src))
                        if c["cell_type"] == "markdown" and re.match(r"#+ .*与真值对照", s))
        assert truth_at > len(cells) // 2, f"{path.name}：真值对照应该在 notebook 后半部分"
        for i, (c, s) in enumerate(zip(cells, src)):
            if c["cell_type"] == "code" and i < truth_at:
                assert not GT_PATTERN.search(s), f"{path.name} 第 {i} 个单元格在真值对照之前读了 gt"
        headings = [s for c, s in zip(cells, src) if c["cell_type"] == "markdown" and s.startswith("#")]
        assert "所以呢" in headings[-1], path.name
        code = [c for c in cells if c["cell_type"] == "code"]
        assert all(c.get("outputs") is not None for c in code)
        assert sum(bool(c.get("outputs")) for c in code) >= len(code) // 2, f"{path.name} 没有保留输出"
