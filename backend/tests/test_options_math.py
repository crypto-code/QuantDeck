import json
import math
from datetime import datetime, timedelta, timezone

import pytest

from app.services.options_math import (
    bs_greeks,
    bs_price,
    enrich_chain,
    implied_vol,
    unusual_flags,
    year_fraction,
)

CASES = [
    (100.0, 100.0, 0.5, 0.05, 0.2, 0.0),
    (100.0, 120.0, 1.0, 0.03, 0.35, 0.02),
    (250.0, 200.0, 0.1, 0.04, 0.5, 0.01),
    (50.0, 55.0, 2.0, 0.0, 0.15, 0.0),
]


@pytest.mark.parametrize("s,k,t,r,v,q", CASES)
def test_put_call_parity(s, k, t, r, v, q):
    c = bs_price(s, k, t, r, v, "call", q)
    p = bs_price(s, k, t, r, v, "put", q)
    assert c - p == pytest.approx(s * math.exp(-q * t) - k * math.exp(-r * t), abs=1e-9)


@pytest.mark.parametrize("kind", ["call", "put"])
@pytest.mark.parametrize("s,k,t,r,v,q", CASES)
def test_greeks_vs_finite_differences(s, k, t, r, v, q, kind):
    g = bs_greeks(s, k, t, r, v, kind, q)
    h = 1e-3 * s
    up = bs_price(s + h, k, t, r, v, kind, q)
    mid = bs_price(s, k, t, r, v, kind, q)
    dn = bs_price(s - h, k, t, r, v, kind, q)
    assert g["delta"] == pytest.approx((up - dn) / (2 * h), abs=1e-5)
    assert g["gamma"] == pytest.approx((up - 2 * mid + dn) / h**2, abs=1e-5)
    dv = 1e-4
    vega_fd = (bs_price(s, k, t, r, v + dv, kind, q) - bs_price(s, k, t, r, v - dv, kind, q)) / (2 * dv)
    assert g["vega"] == pytest.approx(vega_fd / 100.0, abs=1e-5)
    dt = 1e-5
    theta_fd = -(bs_price(s, k, t + dt, r, v, kind, q) - bs_price(s, k, t - dt, r, v, kind, q)) / (2 * dt)
    assert g["theta"] == pytest.approx(theta_fd / 365.0, abs=1e-5)
    dr = 1e-5
    rho_fd = (bs_price(s, k, t, r + dr, v, kind, q) - bs_price(s, k, t, r - dr, v, kind, q)) / (2 * dr)
    assert g["rho"] == pytest.approx(rho_fd / 100.0, abs=1e-5)


@pytest.mark.parametrize("kind", ["call", "put"])
@pytest.mark.parametrize("s,k,t,r,v,q", CASES)
def test_implied_vol_round_trip(s, k, t, r, v, q, kind):
    price = bs_price(s, k, t, r, v, kind, q)
    iv = implied_vol(price, s, k, t, r, kind, q)
    assert iv is not None
    assert bs_price(s, k, t, r, iv, kind, q) == pytest.approx(price, abs=1e-6)
    assert iv == pytest.approx(v, abs=1e-5)


def test_implied_vol_out_of_bounds():
    # Below intrinsic / above spot -> None
    assert implied_vol(0.5, 120, 100, 0.5, 0.01, "call") is None
    assert implied_vol(150, 100, 100, 0.5, 0.01, "call") is None
    assert implied_vol(None, 100, 100, 0.5, 0.01, "call") is None
    assert implied_vol(5, 100, 100, 0.0, 0.01, "call") is None


@pytest.mark.parametrize(
    "args",
    [
        (100, 100, 0, 0.05, 0.2, "call"),
        (100, 100, -1, 0.05, 0.2, "put"),
        (100, 100, 0.5, 0.05, 0, "call"),
        (0, 100, 0.5, 0.05, 0.2, "call"),
        (100, -5, 0.5, 0.05, 0.2, "put"),
        (None, 100, 0.5, 0.05, 0.2, "call"),
        (100, 100, float("nan"), 0.05, 0.2, "call"),
        (100, 100, 0.5, None, 0.2, "call"),
        (100, 100, 0.5, 0.05, 0.2, "straddle"),
    ],
)
def test_degenerate_greeks_none(args):
    g = bs_greeks(*args)
    assert set(g) == {"delta", "gamma", "vega", "theta", "rho"}
    assert all(v is None for v in g.values())


def test_unusual_flags_ratio_rule():
    contracts = [
        {"volume": 600, "openInterest": 100},  # ratio 6, vol >= 500 -> flag
        {"volume": 400, "openInterest": 10},  # vol < 500 -> no
        {"volume": 600, "openInterest": 1000},  # ratio < 1.5 -> no
        {"volume": None, "openInterest": 10},
        {"volume": 700, "openInterest": None},
    ]
    assert unusual_flags(contracts) == [True, False, False, False, False]


def test_unusual_flags_zscore_rule():
    contracts = [{"volume": 10, "openInterest": 100000} for _ in range(20)]
    contracts.append({"volume": 450, "openInterest": 100000})
    flags = unusual_flags(contracts)
    assert flags[-1] is True
    assert not any(flags[:-1])


def test_unusual_flags_zscore_needs_five():
    contracts = [{"volume": 10, "openInterest": None} for _ in range(3)]
    contracts.append({"volume": 450, "openInterest": None})
    contracts.append({"volume": None, "openInterest": None})
    assert unusual_flags(contracts) == [False] * 5
    assert unusual_flags([]) == []


def _future_expiry(days=30):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")


def test_enrich_chain_handles_none_and_missing_iv():
    spot, k, r = 100.0, 100.0, 0.04
    expiry = _future_expiry(30)
    t = year_fraction(expiry)
    true_price = bs_price(spot, k, t, r, 0.3, "call")
    chain = {
        "spot": spot,
        "expiry": expiry,
        "calls": [
            {"strike": k, "lastPrice": 1.0, "bid": true_price, "ask": true_price,
             "volume": 10, "openInterest": 5, "impliedVolatility": 0.0, "inTheMoney": False},
            {"strike": 105.0, "lastPrice": 2.0, "bid": 1.9, "ask": 2.1,
             "volume": None, "openInterest": None, "impliedVolatility": 0.25, "inTheMoney": False},
            {"strike": None, "lastPrice": None, "bid": None, "ask": None,
             "volume": None, "openInterest": None, "impliedVolatility": None, "inTheMoney": None},
            {"strike": 90.0, "lastPrice": float("nan"), "bid": None, "ask": None,
             "volume": 5, "openInterest": 0, "impliedVolatility": float("nan"), "inTheMoney": True},
        ],
        "puts": [
            {"strike": 95.0, "lastPrice": None, "bid": 0, "ask": 0,
             "volume": 900, "openInterest": 100, "impliedVolatility": None, "inTheMoney": False},
        ],
    }
    out = enrich_chain(chain, rate=r, q=0.0)
    assert out is not chain
    assert "delta" not in chain["calls"][0]
    assert out["rate"] == r and out["dividend_yield"] == 0.0

    solved = out["calls"][0]
    assert solved["iv_source"] == "solved"
    expected = bs_greeks(spot, k, t, r, 0.3, "call")
    assert solved["delta"] == pytest.approx(expected["delta"], abs=1e-4)

    yf = out["calls"][1]
    assert yf["iv_source"] == "yfinance"
    assert yf["delta"] is not None and 0 < yf["delta"] < 1

    for row in (out["calls"][2], out["calls"][3], out["puts"][0]):
        assert row["iv_source"] is None
        assert all(row[g] is None for g in ("delta", "gamma", "vega", "theta", "rho"))

    assert out["puts"][0]["unusual"] is True
    assert all(isinstance(c["unusual"], bool) for c in out["calls"])
    json.dumps(out, allow_nan=False)


def test_enrich_chain_bad_input_no_raise():
    out = enrich_chain({"spot": None, "expiry": "garbage", "calls": None, "puts": [None]}, rate=0.04)
    assert out["calls"] == []
    assert out["puts"][0]["delta"] is None
    json.dumps(out, allow_nan=False)


def test_year_fraction():
    assert year_fraction("2000-01-01") == 0.0
    now = datetime(2026, 1, 2, 21, 0, tzinfo=timezone.utc)  # 16:00 EST
    assert year_fraction("2026-01-02", now) == 0.0
    assert year_fraction("2027-01-02", now) == pytest.approx(1.0)
    assert year_fraction("2026-01-03", now) == pytest.approx(1 / 365)
