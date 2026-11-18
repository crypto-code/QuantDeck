from __future__ import annotations

from typing import Any

from app.utils import safe_float

TEXT_FIELDS = (
    "name",
    "sector",
    "industry",
    "country",
    "website",
    "description",
    "logo",
    "exchange",
    "currency",
    "recommendation",
)

INTEGER_FIELDS = ("employees", "analyst_count")

NUMERIC_FIELDS = (
    "market_cap",
    "enterprise_value",
    "pe_ttm",
    "forward_pe",
    "peg",
    "pb",
    "ps",
    "dividend_yield",
    "beta",
    "eps_ttm",
    "eps_forward",
    "revenue_ttm",
    "revenue_growth",
    "earnings_growth",
    "gross_margin",
    "operating_margin",
    "profit_margin",
    "roe",
    "roa",
    "debt_to_equity",
    "current_ratio",
    "free_cashflow",
    "target_mean",
    "target_high",
    "target_low",
    "fifty_two_week_high",
    "fifty_two_week_low",
    "shares_outstanding",
    "float_shares",
    "price",
    "book_value",
    "total_debt",
    "total_cash",
    "net_income",
    "total_equity",
    "fcf_yield",
    "short_ratio",
    "short_pct_float",
    "shares_short",
)

FUNDAMENTAL_FIELDS = TEXT_FIELDS + INTEGER_FIELDS + NUMERIC_FIELDS


def _first(info: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = info.get(key)
        if value is not None and value != "":
            return value
    return None


def _text(info: dict[str, Any], *keys: str) -> str:
    value = _first(info, *keys)
    return str(value).strip() if value is not None else ""


def _number(info: dict[str, Any], *keys: str, scale: float = 1.0) -> float | None:
    value = safe_float(_first(info, *keys))
    return value * scale if value is not None else None


def _integer(info: dict[str, Any], *keys: str) -> int | None:
    value = _number(info, *keys)
    return int(value) if value is not None else None


def _yahoo_dividend_yield(info: dict[str, Any]) -> float | None:
    direct = safe_float(_first(info, "trailingAnnualDividendYield", "dividend_yield"))
    if direct is not None:
        return direct
    raw = safe_float(info.get("dividendYield"))
    return raw / 100.0 if raw is not None else None


def _yahoo_debt_to_equity(info: dict[str, Any]) -> float | None:
    direct = safe_float(info.get("debt_to_equity"))
    if direct is not None:
        return direct
    raw = safe_float(info.get("debtToEquity"))
    return raw / 100.0 if raw is not None else None


def normalize_yahoo_info(info: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": _text(info, "longName", "shortName", "name"),
        "sector": _text(info, "sector"),
        "industry": _text(info, "industry"),
        "country": _text(info, "country"),
        "website": _text(info, "website"),
        "description": _text(info, "longBusinessSummary", "description")[:4000],
        "logo": _text(info, "logo_url", "logo"),
        "exchange": _text(info, "exchange", "fullExchangeName"),
        "currency": _text(info, "currency"),
        "recommendation": _text(info, "recommendationKey", "recommendation").lower(),
        "employees": _integer(info, "fullTimeEmployees", "employees"),
        "analyst_count": _integer(info, "numberOfAnalystOpinions", "analyst_count"),
        "market_cap": _number(info, "market_cap", "marketCap"),
        "enterprise_value": _number(info, "enterprise_value", "enterpriseValue"),
        "pe_ttm": _number(info, "pe_ttm", "pe_ratio", "trailingPE"),
        "forward_pe": _number(info, "forward_pe", "forwardPE"),
        "peg": _number(info, "peg", "pegRatio", "trailingPegRatio"),
        "pb": _number(info, "pb", "priceToBook"),
        "ps": _number(info, "ps", "priceToSalesTrailing12Months"),
        "dividend_yield": _yahoo_dividend_yield(info),
        "beta": _number(info, "beta"),
        "eps_ttm": _number(info, "eps_ttm", "eps", "trailingEps"),
        "eps_forward": _number(info, "eps_forward", "forwardEps"),
        "revenue_ttm": _number(info, "revenue_ttm", "totalRevenue"),
        "revenue_growth": _number(info, "revenue_growth", "revenueGrowth"),
        "earnings_growth": _number(info, "earnings_growth", "earningsGrowth"),
        "gross_margin": _number(info, "gross_margin", "grossMargins"),
        "operating_margin": _number(info, "operating_margin", "operatingMargins"),
        "profit_margin": _number(info, "profit_margin", "profitMargins"),
        "roe": _number(info, "roe", "returnOnEquity"),
        "roa": _number(info, "roa", "returnOnAssets"),
        "debt_to_equity": _yahoo_debt_to_equity(info),
        "current_ratio": _number(info, "current_ratio", "currentRatio"),
        "free_cashflow": _number(info, "free_cashflow", "freeCashflow"),
        "target_mean": _number(info, "target_mean", "targetMeanPrice"),
        "target_high": _number(info, "target_high", "targetHighPrice"),
        "target_low": _number(info, "target_low", "targetLowPrice"),
        "fifty_two_week_high": _number(info, "fifty_two_week_high", "fiftyTwoWeekHigh"),
        "fifty_two_week_low": _number(info, "fifty_two_week_low", "fiftyTwoWeekLow"),
        "shares_outstanding": _number(info, "shares_outstanding", "sharesOutstanding"),
        "float_shares": _number(info, "float_shares", "floatShares"),
        "price": _number(info, "price", "currentPrice", "regularMarketPrice"),
        "book_value": _number(info, "book_value", "bookValue"),
        "total_debt": _number(info, "total_debt", "totalDebt"),
        "total_cash": _number(info, "total_cash", "totalCash"),
        "net_income": _number(info, "net_income", "netIncomeToCommon", "netIncome"),
        "total_equity": _number(info, "total_equity", "totalStockholderEquity"),
        "fcf_yield": _number(info, "fcf_yield"),
        "short_ratio": _number(info, "short_ratio", "shortRatio"),
        "short_pct_float": _number(info, "short_pct_float", "shortPercentOfFloat"),
        "shares_short": _number(info, "shares_short", "sharesShort"),
    }


def normalize_finnhub(
    profile: dict[str, Any] | None,
    metrics: dict[str, Any] | None,
    quote: dict[str, Any] | None,
    recommendations: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    profile = profile or {}
    metric = (metrics or {}).get("metric") or {}
    quote = quote or {}

    market_cap = _number(profile, "marketCapitalization", scale=1_000_000)
    shares = _number(profile, "shareOutstanding", scale=1_000_000)
    float_shares = _number(profile, "floatingShare", scale=1_000_000)
    price = safe_float(quote.get("price"))

    ps = _number(metric, "psTTM")
    revenue = market_cap / ps if market_cap and ps and ps > 0 else None
    book_value = _number(
        metric, "bookValuePerShareQuarterly", "bookValuePerShareAnnual"
    )
    equity = book_value * shares if book_value is not None and shares else None

    analyst_count = None
    recommendation = ""
    recs = recommendations or []
    if recs:
        latest = recs[0]
        counts = {
            "strong_buy": int(latest.get("strongBuy") or 0),
            "buy": int(latest.get("buy") or 0),
            "hold": int(latest.get("hold") or 0),
            "sell": int(latest.get("sell") or 0),
            "strong_sell": int(latest.get("strongSell") or 0),
        }
        analyst_count = sum(counts.values()) or None
        if analyst_count:
            score = (
                5 * counts["strong_buy"]
                + 4 * counts["buy"]
                + 3 * counts["hold"]
                + 2 * counts["sell"]
                + counts["strong_sell"]
            ) / analyst_count
            if score >= 4.5:
                recommendation = "strong_buy"
            elif score >= 3.8:
                recommendation = "buy"
            elif score >= 2.8:
                recommendation = "hold"
            elif score >= 1.8:
                recommendation = "sell"
            else:
                recommendation = "strong_sell"

    return {
        "name": _text(profile, "name"),
        "sector": "",
        "industry": _text(profile, "finnhubIndustry"),
        "country": _text(profile, "country"),
        "website": _text(profile, "weburl"),
        "description": "",
        "logo": _text(profile, "logo"),
        "exchange": _text(profile, "exchange"),
        "currency": _text(profile, "currency"),
        "recommendation": recommendation,
        "employees": None,
        "analyst_count": analyst_count,
        "market_cap": market_cap,
        "enterprise_value": _number(metric, "enterpriseValue", scale=1_000_000),
        "pe_ttm": _number(metric, "peTTM"),
        "forward_pe": _number(metric, "forwardPE"),
        "peg": _number(metric, "pegTTM", "forwardPEG"),
        "pb": _number(metric, "pb"),
        "ps": ps,
        "dividend_yield": _number(metric, "currentDividendYieldTTM", scale=0.01),
        "beta": _number(metric, "beta"),
        "eps_ttm": _number(metric, "epsTTM"),
        "eps_forward": None,
        "revenue_ttm": revenue,
        "revenue_growth": _number(metric, "revenueGrowthTTMYoy", scale=0.01),
        "earnings_growth": _number(metric, "epsGrowthTTMYoy", scale=0.01),
        "gross_margin": _number(metric, "grossMarginTTM", scale=0.01),
        "operating_margin": _number(metric, "operatingMarginTTM", scale=0.01),
        "profit_margin": _number(metric, "netProfitMarginTTM", scale=0.01),
        "roe": _number(metric, "roeTTM", scale=0.01),
        "roa": _number(metric, "roaTTM", scale=0.01),
        "debt_to_equity": _number(metric, "totalDebt/totalEquityAnnual"),
        "current_ratio": _number(metric, "currentRatioQuarterly", "currentRatioAnnual"),
        "free_cashflow": None,
        "target_mean": None,
        "target_high": None,
        "target_low": None,
        "fifty_two_week_high": _number(metric, "52WeekHigh"),
        "fifty_two_week_low": _number(metric, "52WeekLow"),
        "shares_outstanding": shares,
        "float_shares": float_shares,
        "price": price,
        "book_value": book_value,
        "total_debt": None,
        "total_cash": None,
        "net_income": None,
        "total_equity": equity,
        "fcf_yield": None,
    }


def derive_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    out = dict(payload or {})
    price = safe_float(out.get("price"))
    shares = safe_float(out.get("shares_outstanding"))
    book_value = safe_float(out.get("book_value"))
    equity = safe_float(out.get("total_equity"))
    revenue = safe_float(out.get("revenue_ttm"))
    net_income = safe_float(out.get("net_income"))
    eps = safe_float(out.get("eps_ttm"))
    forward_eps = safe_float(out.get("eps_forward"))
    forward_pe = safe_float(out.get("forward_pe"))
    market_cap = safe_float(out.get("market_cap"))
    debt = safe_float(out.get("total_debt"))
    cash = safe_float(out.get("total_cash"))
    free_cashflow = safe_float(out.get("free_cashflow"))

    if shares is None and market_cap and price and price > 0:
        shares = market_cap / price
        out["shares_outstanding"] = shares
    if equity is None and book_value is not None and shares:
        equity = book_value * shares
        out["total_equity"] = equity
    if book_value is None and equity is not None and shares and shares > 0:
        book_value = equity / shares
        out["book_value"] = book_value
    if market_cap is None and price is not None and shares:
        market_cap = price * shares
        out["market_cap"] = market_cap
    if eps is None and net_income is not None and shares and shares > 0:
        eps = net_income / shares
        out["eps_ttm"] = eps
    if net_income is None and eps is not None and shares:
        out["net_income"] = eps * shares
    if forward_eps is None and forward_pe and price and forward_pe > 0:
        out["eps_forward"] = price / forward_pe
    if forward_pe is None and forward_eps and price and forward_eps > 0:
        out["forward_pe"] = price / forward_eps
    if out.get("pe_ttm") is None and price is not None and eps and eps > 0:
        out["pe_ttm"] = price / eps
    if out.get("pb") is None and market_cap is not None and equity and equity > 0:
        out["pb"] = market_cap / equity
    if out.get("ps") is None and market_cap is not None and revenue and revenue > 0:
        out["ps"] = market_cap / revenue
    if out.get("enterprise_value") is None and market_cap is not None:
        out["enterprise_value"] = market_cap + (debt or 0.0) - (cash or 0.0)
    if out.get("fcf_yield") is None and free_cashflow is not None and market_cap and market_cap > 0:
        out["fcf_yield"] = free_cashflow / market_cap
    return out


def merge_payloads(base: dict[str, Any] | None, update: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(base or {})
    for key in FUNDAMENTAL_FIELDS:
        value = (update or {}).get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        merged[key] = value
    return derive_metrics(merged)


def has_fundamental_data(payload: dict[str, Any] | None) -> bool:
    if not payload:
        return False
    return any(
        payload.get(key)
        for key in (
            "market_cap",
            "revenue_ttm",
            "pe_ttm",
            "eps_ttm",
            "pb",
            "ps",
            "price",
        )
    )


def empty_payload() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in TEXT_FIELDS:
        out[key] = ""
    for key in INTEGER_FIELDS + NUMERIC_FIELDS:
        out[key] = None
    return out


def normalize_earnings(events: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for event in events or []:
        raw_date = event.get("date") or event.get("earningsDate") or event.get("period")
        if not raw_date:
            continue
        day = str(raw_date)[:10]
        if day in seen:
            continue
        seen.add(day)
        out.append(
            {
                "date": day,
                "eps_estimate": safe_float(
                    event.get("eps_estimate", event.get("epsEstimate"))
                ),
                "eps_actual": safe_float(event.get("eps_actual", event.get("epsActual"))),
                "revenue_estimate": safe_float(
                    event.get("revenue_estimate", event.get("revenueEstimate"))
                ),
            }
        )
    out.sort(key=lambda item: item["date"], reverse=True)
    return out[:12]
