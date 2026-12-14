import math

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from app.services import risk

Z95 = float(norm.ppf(0.95))


def _returns(n=250, seed=0, cols=("A", "B", "C")):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame(rng.normal(0.0005, 0.015, (n, len(cols))), index=idx, columns=list(cols))


def test_parametric_var_closed_form():
    cov = pd.DataFrame([[0.0004, 0.0001], [0.0001, 0.0009]], index=["A", "B"], columns=["A", "B"])
    w = pd.Series({"A": 1000.0, "B": 2000.0})
    out = risk.parametric_var_es(w, cov, conf=0.95)
    expected = Z95 * math.sqrt(w.values @ cov.values @ w.values)
    assert out["var"] == pytest.approx(expected, abs=1e-3)
    assert out["es"] > out["var"]


def test_parametric_var_zero_corr():
    s = {"A": 0.02, "B": 0.03}
    cov = pd.DataFrame(np.diag([s["A"] ** 2, s["B"] ** 2]), index=["A", "B"], columns=["A", "B"])
    w = {"A": 500.0, "B": 1500.0}
    out = risk.parametric_var_es(w, cov, conf=0.95)
    expected = math.sqrt(sum((w[k] * s[k]) ** 2 for k in w)) * Z95
    assert out["var"] == pytest.approx(expected, abs=1e-3)


def test_historical_es_ge_var():
    out = risk.historical_var_es({"A": 100, "B": 200}, _returns())
    assert out["var"] > 0 and out["es"] >= out["var"]


def test_shrunk_cov_shape_and_fallback():
    r = _returns()
    r["D"] = np.nan
    cov = risk.shrunk_cov(r)
    assert list(cov.columns) == ["A", "B", "C"]
    small = risk.shrunk_cov(_returns(n=10))
    assert small.shape == (3, 3)


def test_component_risk_sums_to_sigma():
    r = _returns()
    cov = risk.shrunk_cov(r)
    w = pd.Series({"A": 1000.0, "B": 3000.0, "C": 500.0})
    sigma = math.sqrt(w.values @ cov.loc[w.index, w.index].values @ w.values)
    attr = risk.risk_attribution(w, cov)
    assert sum(a["component"] for a in attr) == pytest.approx(sigma, rel=1e-4)
    assert sum(a["pct_of_risk"] for a in attr) == pytest.approx(100, abs=1e-2)


def test_return_attribution_sums_to_total():
    r = _returns()
    w = pd.Series({"A": 1000.0, "B": 3000.0, "C": 500.0})
    attr = risk.return_attribution(w, r, 20)
    win = r.tail(20)
    end_val = sum(w[s] * (1 + win[s]).prod() for s in w.index)
    total_ret = end_val / w.sum() - 1
    assert sum(a["contribution"] for a in attr) == pytest.approx(total_ret, abs=1e-5)


def test_drawdown():
    out = risk.drawdown_series({"A": 100, "B": 100}, _returns())
    assert out["series"][0]["value"] == 1.0
    assert out["max_drawdown"] <= 0
    assert all(p["drawdown"] <= 0 for p in out["series"])


def test_scenario_market_down():
    sc = risk.scenarios({"A": 100, "B": 100}, {"A": 1.0, "B": 2.0}, {"A": "Tech", "B": "Energy"}, None)
    m = next(s for s in sc if s["name"] == "Market -10%")
    assert m["pnl"] == pytest.approx(-30)
    up = next(s for s in sc if s["name"] == "Market +10%")
    assert up["pnl"] == pytest.approx(30)
    sec = next(s for s in sc if s["name"] == "Largest sector -15%")
    assert sec["pnl"] == pytest.approx(-15)
    assert not any(s["name"] == "Rates +100bp" for s in sc)


def test_scenario_rates_and_history():
    idx = pd.bdate_range("2019-06-01", "2023-01-31")
    hist = pd.DataFrame({"A": np.linspace(100, 200, len(idx)), "SPY": np.linspace(300, 400, len(idx))}, index=idx)
    sc = risk.scenarios({"A": 100, "B": 100}, {"B": 2.0}, {}, None,
                        rate_betas={"A": -0.05, "B": None}, history=hist)
    names = {s["name"] for s in sc}
    assert "Rates +100bp" in names
    assert "COVID crash (2020-02-19->2020-03-23)" in names
    assert "2022 bear (2022-01-03->2022-10-12)" in names
    covid = next(s for s in sc if s["kind"] == "historical")
    assert "B" in covid["detail"]


def test_empty_inputs():
    e = pd.DataFrame()
    assert risk.shrunk_cov(e).empty
    assert risk.parametric_var_es({}, e)["var"] is None
    assert risk.historical_var_es({}, e)["var"] is None
    assert risk.correlation_matrix(e) == {"symbols": [], "matrix": []}
    assert risk.drawdown_series({}, e)["series"] == []
    assert risk.risk_attribution({}, e) == []
    assert risk.return_attribution({}, e, 20) == []
    assert risk.scenarios({}, {}, {}, e) == []
    rep = risk.portfolio_risk_report({}, None)
    assert rep["scenarios"] == [] and "error" not in rep


def test_correlation_diagonal_and_report_json_safe():
    import json
    r = _returns()
    c = risk.correlation_matrix(r)
    for i in range(len(c["symbols"])):
        assert c["matrix"][i][i] == pytest.approx(1.0)
    rep = risk.portfolio_risk_report({"A": 100, "B": 200, "C": 50}, r, betas={"A": 1.1})
    json.dumps(rep, allow_nan=False)
    assert rep["parametric"]["var"] > 0
