"""流失预测模型：逻辑回归基线 + HistGradientBoosting，按时间切分训练和评估。

背景：给运营一份"未来 k 天最可能不再打开 App 的用户"排序名单，好在流失前干预。
评估要回答三件事：
1. 排得准不准：AUC（随机挑一个流失者和一个留存者，模型把流失者排在前面的概率）、
   PR-AUC（流失者占比不是 50/50 时更敏感）；
2. 概率准不准：Brier 分数、校准曲线（预测 30% 的那群人，实际是不是约 30% 流失）——
   要按概率算期望收益（例如"值不值得发券"）时，概率必须准，光排序准不够；
3. 能不能用：十分位提升（lift）、置换重要性（哪些特征真的有用）——见 churn_eval.py。

为什么要两个模型：逻辑回归简单、可解释、不容易过拟合，是"基线"；梯度提升树能自动学非线性和交互。
如果复杂模型没有明显赢过基线，就该用简单的那个（本数据就是这样，见 notebook 04）。
为什么按时间切分而不是随机切分：上线后永远是"用过去预测未来"；随机切分会让同一段时间的信息
同时出现在训练和测试里，高估效果。（文件按职责拆成 churn_features / churn_model / churn_eval 三个。）
"""
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from src.analysis.churn_eval import permutation_table, reliability_table
from src.analysis.churn_features import CATEGORICAL, NUMERIC, build_dataset, check_time_split
from src.analysis.data_access import last_day

# 长尾的计数/金额先取 log(1+x)：1 次和 10 次交易的差别，比 101 次和 110 次的差别重要得多
LOG_COLS = ["tenure_days", "days_since_open", "active_days_30", "sessions_30", "push_clicks_30", "n_tx_30",
            "n_tx_total", "deposit_usd_total", "nw_now", "total_cost_usd"]
PLAIN_COLS = [c for c in NUMERIC if c not in LOG_COLS]
FEATURES = NUMERIC + CATEGORICAL
MODEL_NAMES = {"logistic": "逻辑回归（基线）", "hist_gbdt": "梯度提升树 HistGradientBoosting"}


def make_preprocessor():
    """数值列：log 变换 + 标准化；类别列：独热编码（测试集出现训练集没见过的类别时忽略，不报错）。"""
    return ColumnTransformer([
        ("log", make_pipeline(FunctionTransformer(np.log1p), StandardScaler()), LOG_COLS),
        ("num", StandardScaler(), PLAIN_COLS),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
    ])


def make_models(seed):
    """两个模型都包在 Pipeline 里：预处理参数只从训练集学，测试集只做 transform（又一处防泄漏）。"""
    return {
        "logistic": make_pipeline(make_preprocessor(), LogisticRegression(max_iter=2000)),
        # early_stopping=False：不让它偷偷随机切一块验证集，结果完全由 random_state 决定、可复现
        "hist_gbdt": make_pipeline(make_preprocessor(), HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, min_samples_leaf=50, early_stopping=False, random_state=seed)),
    }


def fit_models(train, seed):
    models = make_models(seed)
    for m in models.values():
        m.fit(train[FEATURES], train["churned"])
    return models


def evaluate(models, train, test):
    """测试集上的排序、概率两类指标；同时列出训练/测试的流失基础率（基础率漂移会让概率整体偏高或偏低）。"""
    rows = []
    for name, m in models.items():
        p = m.predict_proba(test[FEATURES])[:, 1]
        y = test["churned"].to_numpy()
        rows.append({"model": name, "model_cn": MODEL_NAMES[name], "n_test": len(y),
                     "auc": roc_auc_score(y, p), "pr_auc": average_precision_score(y, p),
                     "brier": brier_score_loss(y, p),
                     # 参照：对每个人都预测"基础率"时的 Brier（什么都不学的模型）
                     "brier_baseline": brier_score_loss(y, np.full(len(y), y.mean())),
                     # 校准：10 组里"平均预测 − 实际流失率"偏得最多的那一组（pp）
                     "max_calibration_gap_pp": reliability_table(y, p)["gap_pp"].abs().max(),
                     "base_rate_train": train["churned"].mean(), "base_rate_test": y.mean(),
                     "mean_pred_test": p.mean(),
                     "label_days": int((test["label_end"] - test["label_start"]).dt.days.iloc[0])})
    return pd.DataFrame(rows)


def predictions(models, test):
    """测试集上每个人的预测概率（宽表：一个模型一列），给校准曲线和十分位表用。"""
    out = test[["user_id", "snapshot", "churned"]].copy()
    for name, m in models.items():
        out[f"p_{name}"] = m.predict_proba(test[FEATURES])[:, 1]
    return out


def run_churn_pipeline(con, train_snapshots, test_snapshot, label_days, seed, with_importance=False,
                       exclude_test_users=None):
    """从仓库到评估的一条龙：检查时间切分 → 造特征 → 训练 → 测试集评估（→ 置换重要性）。

    exclude_test_users：从测试集里剔除的用户（例如测试期内被召回实验干预过的人——他们的"流失"被推送和券改变了，
    不代表模型上线后面对的自然状态）。训练快照都在实验之前，不受影响。
    """
    check_time_split(train_snapshots, test_snapshot, label_days, last_day(con))
    train = build_dataset(con, train_snapshots, label_days)
    test = build_dataset(con, [test_snapshot], label_days)
    if exclude_test_users is not None:
        test = test[~test["user_id"].isin(set(exclude_test_users))].reset_index(drop=True)
    models = fit_models(train, seed)
    result = {"train": train, "test": test, "models": models,
              "metrics": evaluate(models, train, test), "pred": predictions(models, test)}
    if with_importance:
        result["importance"] = pd.concat(
            [permutation_table(m, test[FEATURES], test["churned"], seed).assign(model=name)
             for name, m in models.items()], ignore_index=True)
    return result
