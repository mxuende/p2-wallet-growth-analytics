"""GT4 可检出性：用标准的"快照 + 逻辑回归"方法，能不能从业务表里找回预埋的流失驱动？

做法和真实分析一样：在快照日只用快照之前的数据构造特征，标签是快照后 28 天没有 app_open。
关键点：跨链失败、手续费冲击只发生在活跃交易用户身上，必须控制近期活跃度和交易次数，
否则会被"重度用户才会跨链"混淆。
"""
import numpy as np  # noqa: F401  公式字符串里的 np.log1p 需要它
import pandas as pd
import pytest
import statsmodels.formula.api as smf

SNAPSHOTS = pd.to_datetime(["2026-03-01", "2026-04-01", "2026-05-01"])
GAS_TYPES = ["swap", "bridge", "transfer_out", "withdraw"]


def snapshot_features(main, snap):
    users, ev, tx, bal = (main[k] for k in ("users", "events", "transactions", "balance_daily"))
    opens = ev.loc[ev["event_name"] == "app_open", ["user_id", "event_ts"]]
    past = opens[opens["event_ts"] < snap]
    last = past.groupby("user_id")["event_ts"].max()
    pop = users[users["is_registered"] & (users["register_ts"] < snap - pd.Timedelta(days=7))]
    ids = pop.loc[pop["user_id"].isin(last[last >= snap - pd.Timedelta(days=30)].index), "user_id"]
    f = pd.DataFrame(index=pd.Index(ids, name="user_id"))
    count = lambda df: df.groupby("user_id").size().reindex(f.index, fill_value=0)  # noqa: E731
    f["days_since_open"] = (snap - last.reindex(f.index)).dt.days
    recent = past[past["event_ts"] >= snap - pd.Timedelta(days=30)]
    f["active_days_30"] = count(recent.assign(d=recent["event_ts"].dt.normalize())
                                .drop_duplicates(["user_id", "d"]))
    f["bio"] = f.index.isin(ev.loc[(ev["event_name"] == "biometric_enabled")
                                   & (ev["event_ts"] < snap), "user_id"]).astype(int)
    t = tx[tx["tx_ts"] < snap]
    f["n_gas_tx"] = count(t[t["tx_type"].isin(GAS_TYPES)])
    f["bridge_fail"] = count(t[(t["tx_type"] == "bridge") & (t["status"] == "failed")]).clip(upper=2)
    cost = t["fee_usd"] + t["gas_usd"]
    f["fee_shock"] = count(t[t["tx_type"].isin(GAS_TYPES) & (cost >= 1.5)
                             & (cost >= 0.03 * t["amount_usd"])]).clip(upper=2)
    nw = bal.set_index(["date", "user_id"])["net_worth_usd"]
    now = nw.get(snap - pd.Timedelta(days=1), pd.Series(dtype=float)).reindex(f.index, fill_value=0)
    old = nw.get(snap - pd.Timedelta(days=15), pd.Series(dtype=float)).reindex(f.index, fill_value=0)
    f["nw_drop"] = ((old >= 20) & (now < 0.7 * old)).astype(int)
    f["holding"] = (now >= 50).astype(int)
    future = opens[(opens["event_ts"] >= snap) & (opens["event_ts"] < snap + pd.Timedelta(days=28))]
    f["churn"] = (~f.index.isin(future["user_id"])).astype(int)
    return f


@pytest.mark.slow
def test_churn_drivers_recoverable(full_data):
    f = pd.concat([snapshot_features(full_data["main"], s) for s in SNAPSHOTS])
    model = smf.logit("churn ~ np.log1p(days_since_open) + np.log1p(active_days_30) + bio"
                      " + np.log1p(n_gas_tx) + bridge_fail + fee_shock + nw_drop + holding", f).fit(disp=0)
    print(model.summary().tables[1])
    for driver in ("bridge_fail", "fee_shock", "nw_drop", "np.log1p(days_since_open)"):
        assert model.params[driver] > 0 and model.pvalues[driver] < 0.01, driver
    assert model.params["bio"] < 0 and model.pvalues["bio"] < 0.01
