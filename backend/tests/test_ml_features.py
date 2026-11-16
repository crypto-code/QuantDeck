"""Offline tests for the extra ML feature blocks and train/serve feature parity."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.ml import cross_section, earnings_features, feature_pipeline, macro_features, pit_fundamentals
from app.ml.features import EXTRA_FEATURE_COLUMNS, FEATURE_COLUMNS


@pytest.fixture(autouse=True)
def _isolated_caches(tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "cache_dir", tmp_path)
    macro_features.clear_cache()
    pit_fundamentals.clear_cache()
    cross_section.clear_cache()
    yield
    macro_features.clear_cache()
    pit_fundamentals.clear_cache()
    cross_section.clear_cache()


def _price_frame(symbol: str, index: pd.Index, seed: int | None = None) -> pd.DataFrame:
    rng = np.random.default_rng(seed if seed is not None else sum(map(ord, symbol)))
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.015, len(index))))
    return pd.DataFrame(
        {"open": close * 0.999, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1e6},
        index=index,
    )


# ----------------------------------------------------------------------------- macro

def test_macro_value_dated_d_is_not_visible_on_d():
    days = pd.bdate_range("2024-01-01", periods=120)
    jump_day = days[100]
    rows = []
    for d in days:
        rows.append(("VIXCLS", d.date().isoformat(), 40.0 if d >= jump_day else 15.0))
        rows.append(("DGS10", d.date().isoformat(), 4.0))
    wide = macro_features.wide_from_rows(rows)
    index = pd.Index([d.date() for d in days])
    block = macro_features.macro_feature_block(wide, index)
    assert block.loc[jump_day.date(), "macro_vix"] == pytest.approx(0.15)
    assert block.loc[days[101].date(), "macro_vix"] == pytest.approx(0.40)
    assert block.loc[days[101].date(), "macro_dgs10"] == pytest.approx(4.0)
    assert np.isnan(block.iloc[0]["macro_vix"])  # first observation is only known the day after
    assert set(block.columns) >= {"macro_vix", "macro_vix_z60", "macro_curve_chg20", "macro_oil_ret20"}


def test_macro_empty_adds_no_columns():
    index = pd.Index([d.date() for d in pd.bdate_range("2024-01-01", periods=10)])
    assert macro_features.macro_feature_block(pd.DataFrame(), index).columns.empty


async def test_macro_empty_table_does_not_crash(session_factory):
    async with session_factory() as session:
        wide = await macro_features.load_macro_wide(session, use_cache=False)
    assert wide.empty


# ----------------------------------------------------------------------------- fundamentals

def _fact(start, end, val, filed, form="10-Q"):
    row = {"end": end, "val": val, "filed": filed, "form": form}
    if start:
        row["start"] = start
    return row


def test_q4_is_fy_minus_three_quarters():
    rows = pit_fundamentals._fact_rows(
        {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
            _fact("2024-01-01", "2024-03-31", 100, "2024-05-01"),
            _fact("2024-04-01", "2024-06-30", 110, "2024-08-01"),
            _fact("2024-07-01", "2024-09-30", 120, "2024-11-01"),
            _fact("2024-01-01", "2024-12-31", 470, "2025-02-15", "10-K"),
        ]}}}}},
        "us-gaap",
        ("Revenues",),
        "USD",
    )
    quarters = pit_fundamentals.discrete_quarters(rows)
    q4 = quarters[date(2024, 12, 31)]
    assert q4["val"] == pytest.approx(140)
    assert q4["filed"] == date(2025, 2, 15)
    assert len(quarters) == 4


def test_ytd_cash_flow_quarters_are_differenced():
    rows = pit_fundamentals._fact_rows(
        {"facts": {"us-gaap": {"NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [
            _fact("2024-01-01", "2024-03-31", 50, "2024-05-01"),
            _fact("2024-01-01", "2024-06-30", 120, "2024-08-01"),
            _fact("2024-01-01", "2024-09-30", 200, "2024-11-01"),
            _fact("2024-01-01", "2024-12-31", 300, "2025-02-15", "10-K"),
        ]}}}}},
        "us-gaap",
        ("NetCashProvidedByUsedInOperatingActivities",),
        "USD",
    )
    quarters = pit_fundamentals.discrete_quarters(rows)
    assert [quarters[date(2024, m, d)]["val"] for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))] == [50, 70, 80, 100]


def _synthetic_facts(first_year: int, last_year: int, scale: float = 1.0, restate: bool = False) -> dict:
    revenue, income, cfo, equity, assets, shares = [], [], [], [], [], []
    for year in range(first_year, last_year + 1):
        growth = 1.0 + 0.1 * (year - first_year)
        q_rev = [100 * growth * scale, 110 * growth * scale, 120 * growth * scale, 130 * growth * scale]
        q_ends = [f"{year}-03-31", f"{year}-06-30", f"{year}-09-30"]
        q_starts = [f"{year}-01-01", f"{year}-04-01", f"{year}-07-01"]
        q_filed = [f"{year}-05-01", f"{year}-08-01", f"{year}-11-03"]
        fy_filed = f"{year + 1}-02-17"
        for start, end, filed, val in zip(q_starts, q_ends, q_filed, q_rev):
            revenue.append(_fact(start, end, val, filed))
            income.append(_fact(start, end, val * 0.2, filed))
            equity.append(_fact(None, end, 1000 * growth * scale, filed))
            assets.append(_fact(None, end, 3000 * growth * scale, filed))
            shares.append(_fact(None, filed, 10.0, filed))
        ytd = 0.0
        for end, filed, val in zip(q_ends, q_filed, q_rev):
            ytd += val * 0.25
            cfo.append(_fact(f"{year}-01-01", end, ytd, filed))
        revenue.append(_fact(f"{year}-01-01", f"{year}-12-31", sum(q_rev), fy_filed, "10-K"))
        income.append(_fact(f"{year}-01-01", f"{year}-12-31", sum(q_rev) * 0.2, fy_filed, "10-K"))
        cfo.append(_fact(f"{year}-01-01", f"{year}-12-31", sum(q_rev) * 0.25, fy_filed, "10-K"))
        equity.append(_fact(None, f"{year}-12-31", 1000 * growth * scale, fy_filed))
        assets.append(_fact(None, f"{year}-12-31", 3000 * growth * scale, fy_filed))
        shares.append(_fact(None, fy_filed, 10.0, fy_filed))
        if restate:
            # Next year's 10-K repeats this year's FY revenue restated x3: must be ignored.
            revenue.append(_fact(f"{year}-01-01", f"{year}-12-31", sum(q_rev) * 3, f"{year + 2}-02-17", "10-K"))
    return {
        "facts": {
            "us-gaap": {
                "Revenues": {"units": {"USD": revenue}},
                "NetIncomeLoss": {"units": {"USD": income}},
                "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": cfo}},
                "StockholdersEquity": {"units": {"USD": equity}},
                "Assets": {"units": {"USD": assets}},
            },
            "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": shares}}},
        }
    }


def test_companyfacts_visible_next_session_and_restatements_ignored():
    pit = pit_fundamentals.pit_fundamentals_frame(_synthetic_facts(2022, 2024, restate=True))
    days = pd.bdate_range("2024-01-02", "2025-06-30")
    index = pd.Index([d.date() for d in days])
    close = pd.Series(50.0, index=index)
    block = pit_fundamentals.fundamental_feature_block(pit, close)
    # FY-2023 10-K filed on 2024-02-17 (Saturday) -> visible Monday 2024-02-19.
    before = block.loc[date(2024, 2, 16)]
    after = block.loc[date(2024, 2, 19)]
    assert before["fund_rev_growth_yoy"] != pytest.approx(after["fund_rev_growth_yoy"])
    # Weekday filing: Q1-2024 10-Q filed Wednesday 2024-05-01 -> visible from 2024-05-02 only.
    sales_on_filing_day = block.loc[date(2024, 5, 1), "fund_sales_to_price"]
    sales_next_day = block.loc[date(2024, 5, 2), "fund_sales_to_price"]
    assert sales_on_filing_day != pytest.approx(sales_next_day)
    # TTM after FY-2023 (growth 1.1) = 460 * 1.1; restated x3 values (filed 2025-02-17) never used.
    ttm_2023 = 460 * 1.1
    assert after["fund_sales_to_price"] == pytest.approx(ttm_2023 / 500.0)
    assert after["fund_net_margin"] == pytest.approx(0.2)
    late = block.loc[date(2025, 3, 3)]
    ttm_2024 = 460 * 1.2
    assert late["fund_sales_to_price"] == pytest.approx(ttm_2024 / 500.0)
    assert late["fund_rev_growth_yoy"] == pytest.approx(1.2 / 1.1 - 1)
    assert late["fund_accruals"] == pytest.approx((0.2 - 0.25) * ttm_2024 / (3000 * 1.2))
    assert late["fund_roe"] == pytest.approx(0.2 * ttm_2024 / 1200)
    assert late["fund_earnings_yield"] == pytest.approx(0.2 * ttm_2024 / 500.0)
    assert late["fund_book_to_price"] == pytest.approx(1200 / 500.0)


def test_companyfacts_no_network_means_no_columns():
    index = pd.Index([d.date() for d in pd.bdate_range("2024-01-02", periods=5)])
    assert pit_fundamentals.fundamental_feature_block(pd.DataFrame(), pd.Series(1.0, index=index)).columns.empty
    assert pit_fundamentals.pit_fundamentals_frame({}).empty


# ----------------------------------------------------------------------------- earnings

def test_earnings_report_on_d_affects_d_plus_one_only():
    days = pd.bdate_range("2024-01-01", "2024-12-31")
    index = pd.Index([d.date() for d in days])
    history = {
        "reports": [
            {"date": "2024-02-01", "surprise_pct": 5.0},
            {"date": "2024-05-02", "surprise_pct": 3.0},
            {"date": "2024-08-01", "surprise_pct": -10.0},
        ],
        "next_date": None,
    }
    block = earnings_features.earnings_feature_block(history, index)
    assert np.isnan(block.loc[date(2024, 2, 1), "earn_days_since"])
    assert block.loc[date(2024, 2, 2), "earn_days_since"] == pytest.approx(1 / 63)
    assert block.loc[date(2024, 2, 2), "earn_last_surprise"] == pytest.approx(0.05)
    assert block.loc[date(2024, 5, 2), "earn_last_surprise"] == pytest.approx(0.05)
    assert block.loc[date(2024, 5, 3), "earn_last_surprise"] == pytest.approx(0.03)
    assert block.loc[date(2024, 5, 3), "earn_surprise_streak"] == 2
    assert block.loc[date(2024, 8, 1), "earn_surprise_streak"] == 2
    assert block.loc[date(2024, 8, 2), "earn_surprise_streak"] == -1
    # days_to_next only within 30 calendar days of the next report
    assert np.isnan(block.loc[date(2024, 3, 1), "earn_days_to_next"])
    assert block.loc[date(2024, 4, 25), "earn_days_to_next"] == pytest.approx(5 / 21)
    assert block.loc[date(2024, 5, 2), "earn_days_to_next"] == 0
    assert np.isnan(block.loc[date(2024, 12, 2), "earn_days_to_next"])  # no scheduled date
    scheduled = earnings_features.earnings_feature_block({**history, "next_date": "2024-12-10"}, index)
    assert scheduled.loc[date(2024, 12, 2), "earn_days_to_next"] == pytest.approx(6 / 21)


def test_parse_earnings_dates_frame():
    idx = pd.DatetimeIndex(
        [pd.Timestamp("2030-01-30 16:00", tz="America/New_York"), pd.Timestamp("2024-10-30 16:00", tz="America/New_York")]
    )
    frame = pd.DataFrame({"EPS Estimate": [1.5, 1.0], "Reported EPS": [np.nan, 1.1], "Surprise(%)": [np.nan, 10.0]}, index=idx)
    parsed = earnings_features.parse_earnings_dates(frame)
    assert parsed["reports"] == [{"date": "2024-10-30", "eps_actual": 1.1, "eps_estimate": 1.0, "surprise_pct": 10.0}]
    assert parsed["next_date"] == "2030-01-30"


# ----------------------------------------------------------------------------- flags

def test_missingness_flag_rule():
    rates = {column: {"missing_fraction": 0.0} for column in EXTRA_FEATURE_COLUMNS}
    rates["macro_vix"] = {"missing_fraction": 0.005}  # < 1% -> feature, no flag
    rates["fund_roe"] = {"missing_fraction": 0.30}  # in range -> feature + flag
    rates["earn_days_to_next"] = {"missing_fraction": 0.80}
    rates["sect_rel_ey"] = {"missing_fraction": 0.995}  # >= 99% -> excluded
    features, flags, excluded = feature_pipeline.select_extra_columns(rates)
    assert "macro_vix" in features and "macro_vix_missing" not in flags
    assert "fund_roe" in features and "fund_roe_missing" in flags
    assert "earn_days_to_next_missing" in flags
    assert "sect_rel_ey" not in features and "sect_rel_ey" in excluded


def test_flags_computed_before_fill_and_values_clipped():
    index = pd.Index([d.date() for d in pd.bdate_range("2024-01-01", periods=80)])
    frame = _price_frame("X", index)
    out = feature_pipeline.build_feature_frame(frame, None, None)
    for column in EXTRA_FEATURE_COLUMNS:
        assert column in out.columns and f"{column}_missing" in out.columns
        assert (out[f"{column}_missing"] == 1).all() and (out[column] == 0).all()
    base = [c for c in FEATURE_COLUMNS if c in out.columns]
    assert not out[base].isna().any().any()
    assert out[base].abs().max().max() <= 20
    plain = feature_pipeline.build_feature_frame(frame, None, None, include_extra=False)
    assert not any(c in plain.columns for c in EXTRA_FEATURE_COLUMNS)


# ----------------------------------------------------------------------------- train/serve parity

SYMBOLS = {"AAA": "Tech", "BBB": "Tech", "CCC": "Tech", "DDD": "Energy"}


async def _seed_db(session_factory, days: pd.DatetimeIndex) -> None:
    from app.models import Bar, MacroObservation, Ticker

    async with session_factory() as session:
        for i, symbol in enumerate(list(SYMBOLS) + ["SPY"]):
            frame = _price_frame(symbol, days, seed=i + 1)
            for d, row in frame.iterrows():
                session.add(Bar(symbol=symbol, timeframe="1d", ts=datetime.combine(d.date(), datetime.min.time()),
                                open=row.open, high=row.high, low=row.low, close=row.close, volume=row.volume))
        for symbol, sector in SYMBOLS.items():
            session.add(Ticker(symbol=symbol, sector=sector))
        rng = np.random.default_rng(7)
        for sid, base in {"VIXCLS": 18, "DGS2": 4, "DGS10": 4.4, "T10Y2Y": 0.4, "BAMLH0A0HYM2": 3.5,
                          "DTWEXBGS": 120, "DCOILWTICO": 75}.items():
            vals = base + np.cumsum(rng.normal(0, 0.05, len(days)))
            for d, v in zip(days, vals):
                session.add(MacroObservation(series_id=sid, date=d.date().isoformat(), value=float(v)))
        await session.commit()


async def test_training_and_serving_features_match(session_factory, monkeypatch):
    from app.config import settings
    from app.ml import dataset, predictor

    days = pd.bdate_range(end=date.today() - timedelta(days=1), periods=420)
    await _seed_db(session_factory, days)
    monkeypatch.setattr(settings, "market_universe", ",".join(SYMBOLS))
    first_year = days[0].year - 2

    async def fake_facts(symbol, *, allow_network=True):
        if symbol == "DDD":
            return None  # e.g. no SEC filer -> fundamentals missing for this symbol
        return _synthetic_facts(first_year, days[-1].year, scale=1.0 + 0.1 * (ord(symbol[0]) - 65))

    async def fake_earnings(symbol, *, allow_network=True):
        reports = [{"date": d.date().isoformat(), "surprise_pct": float((k % 3) - 1) * 4}
                   for k, d in enumerate(days[30::63])]
        return {"reports": reports, "next_date": (date.today() + timedelta(days=10)).isoformat()}

    async def fail(*_a, **_k):  # any network access is a test failure
        raise AssertionError("network used")

    monkeypatch.setattr(pit_fundamentals, "get_companyfacts", fake_facts)
    monkeypatch.setattr(earnings_features, "get_earnings_history", fake_earnings)
    monkeypatch.setattr(pit_fundamentals, "_fetch_facts", fail)
    monkeypatch.setattr(earnings_features, "_fetch_sync", fail)

    async with session_factory() as session:
        panel = await dataset.build_panel(session, list(SYMBOLS), horizon=5, window=32, min_rows=220)
    assert set(panel.symbols) == set(SYMBOLS)
    cols = panel.feature_cols
    for expected in ("macro_vix", "fund_earnings_yield", "earn_days_since", "sect_rel_mom_20"):
        assert expected in cols
    assert "fund_earnings_yield_missing" in cols  # DDD has no fundamentals -> ~25% missing
    coverage = panel.meta["feature_coverage"]["fund_earnings_yield"]
    assert 0.0 < coverage["missing_fraction"] < 1.0 and coverage["flagged"]
    stats = panel.save_stats()

    for symbol in SYMBOLS:
        async with session_factory() as session:
            featured = await predictor._load_featured(session, symbol, groups=set(feature_pipeline.ALL_GROUPS))
        assert set(cols) <= set(featured.columns)
        served = predictor._arch_vector(featured, stats)
        trained = panel.arrays[panel.symbols.index(symbol)]
        assert served.shape == trained.shape
        np.testing.assert_allclose(served[-1], trained[-1], rtol=1e-5, atol=1e-5)
        np.testing.assert_allclose(served[-60:], trained[-60:], rtol=1e-5, atol=1e-5)
        last = featured.iloc[-1]
        assert last["macro_vix"] > 0 and last["earn_days_to_next_missing"] == 0
        assert featured["sect_rel_mom_20"].abs().sum() > 0  # (the sector's middle member can be 0)
        if symbol != "DDD":
            assert last["fund_earnings_yield"] > 0 and featured["sect_rel_ey"].abs().sum() > 0


async def test_build_panel_without_extra_features_has_base_columns_only(session_factory, monkeypatch):
    from app.ml import dataset

    days = pd.bdate_range(end=date.today() - timedelta(days=1), periods=300)
    await _seed_db(session_factory, days)
    async with session_factory() as session:
        panel = await dataset.build_panel(session, list(SYMBOLS), horizon=5, window=32, extra_features=False)
    assert all(c in FEATURE_COLUMNS for c in panel.feature_cols)
