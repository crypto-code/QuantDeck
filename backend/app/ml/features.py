from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
import pandas as pd

HORIZONS = [1, 5, 10]

FEATURE_COLUMNS = [
    "ret_1",
    "ret_2",
    "ret_3",
    "ret_5",
    "ret_10",
    "ret_20",
    "log_ret_1",
    "gap",
    "sma_5_ratio",
    "sma_10_ratio",
    "sma_20_ratio",
    "sma_50_ratio",
    "sma_200_ratio",
    "ema_12_ratio",
    "ema_26_ratio",
    "sma_20_slope",
    "rsi_14",
    "macd_norm",
    "macd_signal_norm",
    "macd_hist_norm",
    "bb_pctb",
    "bb_width",
    "atr_pct",
    "stoch_k",
    "stoch_d",
    "roc_10",
    "vol_z_20",
    "obv_slope_5",
    "vol_20",
    "vol_ratio_5_20",
    "range_pct",
    "dist_52w_high",
    "dist_52w_low",
    "range_pos_20",
    "beta_spy_60",
    "spy_rel_5",
    "adx_14",
    "news_sent_ema3",
    "news_sent_ema7",
    "news_sent_disp",
    "news_vol_z",
    "news_novelty",
    "news_pulse",
    "ev_earnings",
    "ev_rating",
    "ev_ma",
    "ev_legal",
    "ev_guidance",
    "ev_product",
    "ev_macro",
    "dow_sin",
    "dow_cos",
    "month_sin",
    "month_cos",
    "cal_opex_week",   # 1 if week of monthly options expiration (3rd Friday)
    "cal_quarter_end", # 1 if last 5 trading days of a calendar quarter
]

NEWS_FEATURES = [
    "news_sent_ema3",
    "news_sent_ema7",
    "news_sent_disp",
    "news_vol_z",
    "news_novelty",
    "news_pulse",
]

EVENT_FLAGS = ["earnings", "rating", "ma", "legal", "guidance", "product", "macro"]

# ---- Extra (non-price) feature blocks. Built by app.ml.feature_pipeline; kept out of
# FEATURE_COLUMNS so snapshot/insight code and old models are unaffected. Values are scaled
# so that the shared clip(-20, 20) is a no-op for realistic inputs.
MACRO_COLUMNS = [
    "macro_vix",  # VIX / 100
    "macro_vix_z60",
    "macro_vix_pct",  # 252-day rolling percentile [0,1]
    "macro_dgs2",  # pct
    "macro_dgs10",  # pct
    "macro_curve",  # T10Y2Y, pct
    "macro_curve_chg20",
    "macro_hy_oas",  # pct
    "macro_hy_oas_chg20",
    "macro_usd_ret20",
    "macro_oil_ret20",
]
FUNDAMENTAL_COLUMNS = [
    "fund_rev_growth_yoy",
    "fund_net_margin",
    "fund_roe",
    "fund_earnings_yield",
    "fund_book_to_price",
    "fund_sales_to_price",
    "fund_accruals",
    "fund_short_ratio",
    "fund_short_pct_float",
]
EARNINGS_COLUMNS = [
    "earn_days_since",  # trading days since last report / 63, capped at 2
    "earn_last_surprise",  # surprise % / 100, clipped to [-1, 1]
    "earn_surprise_streak",  # signed consecutive beats (+) / misses (-), capped at +-8
    "earn_days_to_next",  # trading days to next report / 21 (only when <= 30 calendar days)
]
SECTOR_COLUMNS = [
    "sect_rel_mom_20",
    "sect_rel_mom_60",
    "sect_rel_mom_120",
    "sect_rel_ey",
]
EXTRA_FEATURE_GROUPS: dict[str, list[str]] = {
    "macro": MACRO_COLUMNS,
    "fundamentals": FUNDAMENTAL_COLUMNS,
    "earnings": EARNINGS_COLUMNS,
    "sector": SECTOR_COLUMNS,
}
EXTRA_FEATURE_COLUMNS = [column for columns in EXTRA_FEATURE_GROUPS.values() for column in columns]
MISSING_SUFFIX = "_missing"
EXTRA_FLAG_COLUMNS = [f"{column}{MISSING_SUFFIX}" for column in EXTRA_FEATURE_COLUMNS]

# Embedding PCA block - added to feature_cols only when use_embedding_features=True.
# Raw 384-dim embeddings (emb_raw_*) are intermediate and never stored in the final Panel;
# they are PCA-reduced to EMB_PCA_COMPONENTS dimensions before Panel creation.
EMB_RAW_DIM = 384
EMB_PCA_COMPONENTS = 32
EMBEDDING_PCA_COLUMNS = [f"emb_pc{i}" for i in range(EMB_PCA_COMPONENTS)]
EMBEDDING_MISSING_FLAG = "emb_missing"  # single missing flag for the whole block
MIN_EMBEDDING_COVERAGE = 0.10  # at least 10% of training rows must have news embeddings


def feature_group(column: str) -> str | None:
    """Extra-feature group of a column (or of its `_missing` flag); None for base features."""
    base = column[: -len(MISSING_SUFFIX)] if column.endswith(MISSING_SUFFIX) else column
    for group, columns in EXTRA_FEATURE_GROUPS.items():
        if base in columns:
            return group
    return None


def _safe(series: pd.Series) -> pd.Series:
    return series.replace([np.inf, -np.inf], np.nan)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = atr(df, period).replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / tr
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, adjust=False).mean()


def obv(df: pd.DataFrame) -> pd.Series:
    direction = np.sign(df["close"].diff()).fillna(0)
    return (direction * df["volume"].fillna(0)).cumsum()


def compute_features(
    df: pd.DataFrame,
    spy_df: pd.DataFrame | None = None,
    signal_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build a leakage-safe feature frame. Every feature at row t uses data up to t."""
    if df is None or len(df) < 30:
        return pd.DataFrame()

    out = pd.DataFrame(index=df.index)
    close = pd.to_numeric(df["close"], errors="coerce")
    high = pd.to_numeric(df["high"], errors="coerce")
    low = pd.to_numeric(df["low"], errors="coerce")
    open_ = pd.to_numeric(df["open"], errors="coerce")
    volume = pd.to_numeric(df.get("volume", pd.Series(0, index=df.index)), errors="coerce").fillna(0)

    out["close"] = close
    for n in (1, 2, 3, 5, 10, 20):
        out[f"ret_{n}"] = close.pct_change(n)
    out["log_ret_1"] = np.log(close / close.shift(1))
    out["gap"] = open_ / close.shift(1) - 1

    for n in (5, 10, 20, 50, 200):
        sma = close.rolling(n).mean()
        out[f"sma_{n}_ratio"] = close / sma - 1
    out["ema_12_ratio"] = close / close.ewm(span=12, adjust=False).mean() - 1
    out["ema_26_ratio"] = close / close.ewm(span=26, adjust=False).mean() - 1
    sma20 = close.rolling(20).mean()
    out["sma_20_slope"] = sma20.pct_change(5)

    out["rsi_14"] = rsi(close) / 100.0
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    out["macd_norm"] = macd / close
    out["macd_signal_norm"] = signal / close
    out["macd_hist_norm"] = (macd - signal) / close

    std20 = close.rolling(20).std()
    upper = sma20 + 2 * std20
    lower = sma20 - 2 * std20
    out["bb_pctb"] = (close - lower) / (upper - lower).replace(0, np.nan)
    out["bb_width"] = (upper - lower) / sma20.replace(0, np.nan)
    out["atr_pct"] = atr(df) / close

    low14 = low.rolling(14).min()
    high14 = high.rolling(14).max()
    out["stoch_k"] = (close - low14) / (high14 - low14).replace(0, np.nan)
    out["stoch_d"] = out["stoch_k"].rolling(3).mean()
    out["roc_10"] = close.pct_change(10)

    vol_mean20 = volume.rolling(20).mean()
    vol_std20 = volume.rolling(20).std()
    out["vol_z_20"] = (volume - vol_mean20) / vol_std20.replace(0, np.nan)
    obv_series = obv(df)
    out["obv_slope_5"] = obv_series.diff(5) / vol_mean20.replace(0, np.nan)
    out["vol_20"] = close.pct_change().rolling(20).std() * math.sqrt(252)
    out["vol_ratio_5_20"] = (
        close.pct_change().rolling(5).std() / close.pct_change().rolling(20).std().replace(0, np.nan)
    )
    out["range_pct"] = (high - low) / close

    high252 = high.rolling(252, min_periods=60).max()
    low252 = low.rolling(252, min_periods=60).min()
    out["dist_52w_high"] = close / high252 - 1
    out["dist_52w_low"] = close / low252 - 1
    low20 = low.rolling(20).min()
    high20 = high.rolling(20).max()
    out["range_pos_20"] = (close - low20) / (high20 - low20).replace(0, np.nan)

    returns = close.pct_change()
    if spy_df is not None and not spy_df.empty:
        spy_close = pd.to_numeric(spy_df["close"], errors="coerce").reindex(out.index).ffill()
        spy_ret = spy_close.pct_change()
        cov = returns.rolling(60).cov(spy_ret)
        var = spy_ret.rolling(60).var().replace(0, np.nan)
        out["beta_spy_60"] = cov / var
        out["spy_rel_5"] = close.pct_change(5) - spy_close.pct_change(5)
    else:
        out["beta_spy_60"] = 1.0
        out["spy_rel_5"] = 0.0

    out["adx_14"] = adx(df) / 100.0

    if signal_df is not None and not signal_df.empty:
        sig = signal_df.copy()
        if "date" in sig.columns:
            sig = sig.set_index("date")
        sig.index = pd.Index([pd.Timestamp(x).date() for x in sig.index])
        aligned = sig.reindex(out.index).ffill(limit=5)
        for column, target in [
            ("sentiment_ema_3", "news_sent_ema3"),
            ("sentiment_ema_7", "news_sent_ema7"),
            ("sentiment_dispersion", "news_sent_disp"),
            ("news_volume_z", "news_vol_z"),
            ("novelty", "news_novelty"),
            ("news_pulse", "news_pulse"),
        ]:
            out[target] = pd.to_numeric(aligned.get(column), errors="coerce").fillna(0.0)
        flags = aligned.get("event_flags_json")

        def flag_value(value: Any, flag: str) -> float:
            if isinstance(value, dict):
                return float(bool(value.get(flag)))
            if isinstance(value, str):
                try:
                    return float(bool(json.loads(value).get(flag)))
                except (TypeError, ValueError):
                    return 0.0
            return 0.0

        for flag in EVENT_FLAGS:
            if flags is not None:
                out[f"ev_{flag}"] = flags.apply(lambda value, f=flag: flag_value(value, f))
            else:
                out[f"ev_{flag}"] = 0.0
    else:
        for column in NEWS_FEATURES:
            out[column] = 0.0
        for flag in EVENT_FLAGS:
            out[f"ev_{flag}"] = 0.0

    dates = pd.to_datetime(out.index)
    dow = dates.dayofweek.values
    month = dates.month.values
    out["dow_sin"] = np.sin(2 * np.pi * dow / 5)
    out["dow_cos"] = np.cos(2 * np.pi * dow / 5)
    out["month_sin"] = np.sin(2 * np.pi * (month - 1) / 12)
    out["month_cos"] = np.cos(2 * np.pi * (month - 1) / 12)

    # OpEx week: week containing the 3rd Friday of each month (US options expiration)
    third_fridays = set()
    for ts in dates:
        year, m = ts.year, ts.month
        # Find 3rd Friday of that month
        first = pd.Timestamp(year=year, month=m, day=1)
        days_to_friday = (4 - first.dayofweek) % 7  # 4 = Friday
        third_fri = first + pd.Timedelta(days=days_to_friday + 14)
        third_fridays.add(third_fri.date())
    opex_flags = []
    for ts in dates:
        week_start = ts - pd.Timedelta(days=ts.dayofweek)  # Monday of that week
        week_dates = {(week_start + pd.Timedelta(days=i)).date() for i in range(5)}
        opex_flags.append(1.0 if week_dates & third_fridays else 0.0)
    out["cal_opex_week"] = opex_flags

    # Quarter-end: last 5 trading days of Q1/Q2/Q3/Q4 (Mar, Jun, Sep, Dec)
    quarter_ends = [pd.Timestamp(year=y, month=m, day=1) + pd.offsets.MonthEnd(0)
                    for y in range(dates.min().year - 1, dates.max().year + 2)
                    for m in (3, 6, 9, 12)]
    qe_flags = np.zeros(len(dates), dtype=float)
    for qe in quarter_ends:
        # Last 5 trading days of each quarter = 7 calendar days before quarter-end
        window_start = qe - pd.Timedelta(days=7)
        mask = (dates >= window_start) & (dates <= qe)
        qe_flags[np.asarray(mask)] = 1.0
    out["cal_quarter_end"] = qe_flags

    for horizon in HORIZONS:
        out[f"target_{horizon}"] = close.shift(-horizon) / close - 1

    features = [c for c in FEATURE_COLUMNS if c in out.columns]
    out[features] = out[features].replace([np.inf, -np.inf], np.nan)
    return out


def latest_snapshot(
    featured: pd.DataFrame, lookback: int = 252
) -> dict[str, Any]:
    if featured.empty:
        return {"features": [], "as_of": None}
    row = featured.iloc[-1]
    window = featured.tail(lookback)
    items = []
    for column in FEATURE_COLUMNS:
        if column not in featured.columns:
            continue
        value = float(row[column]) if pd.notna(row[column]) else 0.0
        series = window[column].dropna()
        if len(series) > 20:
            mean = float(series.mean())
            std = float(series.std())
            z = (value - mean) / std if std > 0 else 0.0
            percentile = float((series <= value).mean() * 100)
        else:
            z, percentile = 0.0, 50.0
        items.append(
            {
                "name": column,
                "value": round(value, 6),
                "z": round(z, 3),
                "percentile": round(percentile, 1),
            }
        )
    items.sort(key=lambda x: abs(x["z"]), reverse=True)
    return {
        "features": items,
        "as_of": str(featured.index[-1]),
        "close": float(row.get("close") or 0),
    }


def technicals(df: pd.DataFrame) -> dict[str, Any]:
    if df is None or len(df) < 30:
        return {}
    close = pd.to_numeric(df["close"], errors="coerce")
    sma20 = close.rolling(20).mean()
    sma50 = close.rolling(50).mean()
    sma200 = close.rolling(200, min_periods=60).mean()
    rsi_series = rsi(close)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd_series = ema12 - ema26
    signal_series = macd_series.ewm(span=9, adjust=False).mean()
    hist = macd_series - signal_series
    std20 = close.rolling(20).std()
    upper = sma20 + 2 * std20
    lower = sma20 - 2 * std20
    atr_series = atr(df)
    low14 = pd.to_numeric(df["low"], errors="coerce").rolling(14).min()
    high14 = pd.to_numeric(df["high"], errors="coerce").rolling(14).max()
    stoch_k = (close - low14) / (high14 - low14).replace(0, np.nan) * 100
    stoch_d = stoch_k.rolling(3).mean()
    volume = pd.to_numeric(df.get("volume", pd.Series(0, index=df.index)), errors="coerce").fillna(0)

    def last(series: pd.Series) -> float | None:
        if series is None or series.empty:
            return None
        value = series.iloc[-1]
        return float(value) if pd.notna(value) else None

    latest_close = last(close)
    prev_close = float(close.iloc[-2]) if len(close) > 1 else latest_close
    change = (latest_close - prev_close) if latest_close and prev_close else 0.0

    golden = (
        sma50.iloc[-1] > sma200.iloc[-1] and sma50.iloc[-2] <= sma200.iloc[-2]
        if len(close) > 202 and pd.notna(sma200.iloc[-1])
        else False
    )
    death = (
        sma50.iloc[-1] < sma200.iloc[-1] and sma50.iloc[-2] >= sma200.iloc[-2]
        if len(close) > 202 and pd.notna(sma200.iloc[-1])
        else False
    )

    def series_payload(series: pd.Series, digits: int = 4) -> list[dict[str, Any]]:
        out = []
        for idx, value in series.tail(260).items():
            if pd.isna(value):
                continue
            out.append({"date": str(idx), "value": round(float(value), digits)})
        return out

    return {
        "as_of": str(df.index[-1]),
        "close": latest_close,
        "change": round(change, 4),
        "change_pct": round(change / prev_close * 100, 4) if prev_close else 0.0,
        "rsi_14": round(last(rsi_series) or 50, 2),
        "macd": round(last(macd_series) or 0, 4),
        "macd_signal": round(last(signal_series) or 0, 4),
        "macd_hist": round(last(hist) or 0, 4),
        "sma_20": round(last(sma20) or 0, 3),
        "sma_50": round(last(sma50) or 0, 3),
        "sma_200": round(last(sma200) or 0, 3),
        "bb_upper": round(last(upper) or 0, 3),
        "bb_lower": round(last(lower) or 0, 3),
        "bb_width": round(float((last(upper) or 0) - (last(lower) or 0)) / (last(sma20) or 1), 4),
        "atr_14": round(last(atr_series) or 0, 3),
        "atr_pct": round((last(atr_series) or 0) / latest_close * 100, 3) if latest_close else 0,
        "stoch_k": round(last(stoch_k) or 50, 2),
        "stoch_d": round(last(stoch_d) or 50, 2),
        "volume": float(volume.iloc[-1]) if len(volume) else 0,
        "volume_z": round(
            float((volume.iloc[-1] - volume.tail(20).mean()) / (volume.tail(20).std() or 1)), 2
        )
        if len(volume) > 20
        else 0,
        "high_52w": round(float(close.tail(252).max()), 3),
        "low_52w": round(float(close.tail(252).min()), 3),
        "pct_from_high": round((latest_close / float(close.tail(252).max()) - 1) * 100, 2),
        "pct_from_low": round((latest_close / float(close.tail(252).min()) - 1) * 100, 2),
        "trend": "up" if last(sma50) and last(sma200) and last(sma50) > last(sma200) else "down",
        "golden_cross": bool(golden),
        "death_cross": bool(death),
        "series": {
            "close": series_payload(close, 2),
            "sma_20": series_payload(sma20, 2),
            "sma_50": series_payload(sma50, 2),
            "sma_200": series_payload(sma200, 2),
            "rsi_14": series_payload(rsi_series, 2),
            "macd": series_payload(macd_series, 4),
            "macd_signal": series_payload(signal_series, 4),
            "macd_hist": series_payload(hist, 4),
            "bb_upper": series_payload(upper, 2),
            "bb_lower": series_payload(lower, 2),
        },
    }
