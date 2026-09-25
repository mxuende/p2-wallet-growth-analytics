"""流失模型的评估与解读：校准曲线、十分位提升、置换重要性、驱动因素（带置信区间的逻辑回归系数）。

背景：AUC 只说明"排序还行"，业务要的是：
- 名单怎么用：按风险从高到低分 10 档，前 10% 的人流失率是平均的几倍（lift）？覆盖了多少流失者？
- 概率能不能直接拿来算账：校准曲线——预测 40% 的一群人，实际流失是不是约 40%？
- 为什么流失：置换重要性（打乱某个特征后 AUC 掉多少 = 模型有多依赖它）
  和逻辑回归系数（控制其他特征后，这个特征每变一点，流失的对数几率变多少）。
  两者都是"关联"，不是因果：例如"跨链失败"和流失相关，可能部分是因为重度用户才跨链。
"""
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from sklearn.inspection import permutation_importance


def permutation_table(model, X, y, seed, n_repeats=5):
    """在**测试集**上做置换重要性（训练集上算会高估过拟合的特征）。评分用 AUC 的下降量。"""
    r = permutation_importance(model, X, y, scoring="roc_auc", n_repeats=n_repeats, random_state=seed)
    out = pd.DataFrame({"feature": X.columns, "auc_drop_mean": r.importances_mean,
                        "auc_drop_std": r.importances_std})
    out = out.sort_values(["auc_drop_mean", "feature"], ascending=[False, True]).reset_index(drop=True)
    out["rank"] = np.arange(1, len(out) + 1)
    return out


def reliability_table(y, p, n_bins=10):
    """校准曲线的数据：按预测概率分成人数相等的 n_bins 组，比较"平均预测"和"实际流失率"。"""
    df = pd.DataFrame({"y": np.asarray(y), "p": np.asarray(p)})
    df["bin"] = pd.qcut(df["p"].rank(method="first"), n_bins, labels=False) + 1
    g = df.groupby("bin").agg(n=("y", "size"), mean_pred=("p", "mean"), observed_rate=("y", "mean"))
    g["gap_pp"] = 100 * (g["mean_pred"] - g["observed_rate"])
    return g.reset_index()


def decile_lift(y, p):
    """十分位表：第 1 档 = 风险最高的 10%。lift = 该档流失率 / 总体流失率；cum_capture = 累计抓到的流失者占比。"""
    df = pd.DataFrame({"y": np.asarray(y), "p": np.asarray(p)})
    # rank(method="first") 让分数并列的人也能稳定地分档（结果可复现）
    df["decile"] = 10 - pd.qcut(df["p"].rank(method="first"), 10, labels=False)
    g = df.groupby("decile").agg(n=("y", "size"), churners=("y", "sum"), churn_rate=("y", "mean"),
                                 mean_pred=("p", "mean"))
    g["lift"] = g["churn_rate"] / df["y"].mean()
    g["cum_capture"] = g["churners"].cumsum() / df["y"].sum()
    return g.reset_index()


def driver_logit(train, log_cols, plain_cols, categorical):
    """可解释的驱动因素：在训练集上拟合逻辑回归，报告每个数值特征的系数、几率比和 95% CI。

    同一个用户会出现在多个快照里，样本不独立 → 用"按用户聚类"的稳健标准误，否则 p 值会过于乐观。
    """
    terms = [f"np.log1p({c})" for c in log_cols] + list(plain_cols) + [f"C({c})" for c in categorical]
    model = smf.logit("churned ~ " + " + ".join(terms), data=train).fit(
        disp=0, maxiter=200, cov_type="cluster", cov_kwds={"groups": train["user_id"].to_numpy()})
    ci = model.conf_int()
    out = pd.DataFrame({"term": model.params.index, "coef": model.params.to_numpy(),
                        "ci_low": ci[0].to_numpy(), "ci_high": ci[1].to_numpy(),
                        "p_value": model.pvalues.to_numpy()})
    out = out[~out["term"].str.startswith(("Intercept", "C("))].copy()      # 只保留数值特征
    out["feature"] = out["term"].str.replace(r"np\.log1p\((.*)\)", r"\1", regex=True)
    out["odds_ratio"] = np.exp(out["coef"])
    out["direction"] = np.where(out["p_value"] >= 0.05, "不显著",
                                np.where(out["coef"] > 0, "↑ 流失风险", "↓ 流失风险"))
    return out[["feature", "term", "coef", "odds_ratio", "ci_low", "ci_high", "p_value", "direction"]]


def snapshot_base_rates(train, test):
    """每个快照的人数和流失基础率：快照日、标签窗口选在哪里，会直接改变基础率（例如窗口里有大跌周）。"""
    both = pd.concat([train.assign(split="train"), test.assign(split="test")])
    g = both.groupby(["split", "snapshot", "label_end"]).agg(n_users=("churned", "size"),
                                                             churn_rate=("churned", "mean"))
    g = g.reset_index().sort_values("snapshot").reset_index(drop=True)
    for col in ("snapshot", "label_end"):
        g[col] = g[col].dt.strftime("%Y-%m-%d")     # 标签窗口是 [snapshot, label_end)，左闭右开
    return g[["split", "snapshot", "label_end", "n_users", "churn_rate"]]
