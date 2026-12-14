from __future__ import annotations

import logging
from datetime import date, datetime, time, timezone
from typing import Any, Iterable

import httpx

from app.config import settings
from app.services.cache import cache
from app.services.symbols import profile_candidates
from app.utils import safe_float

log = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SUBMISSIONS_FILE_URL = "https://data.sec.gov/submissions/{name}"
FILING_INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/"
FILING_DOC_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"
HEADERS = {
    "User-Agent": settings.sec_user_agent,
    "Accept": "application/json",
}

REVENUE_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
)
NET_INCOME_TAGS = ("NetIncomeLoss", "ProfitLoss")
EQUITY_TAGS = (
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
)
CASH_TAGS = (
    "CashAndCashEquivalentsAtCarryingValue",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
)
CFO_TAGS = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)
CAPEX_TAGS = (
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireProductiveAssets",
)

SEC_ITEM_LABELS = {
    "1.01": "Entry into a Material Definitive Agreement",
    "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership",
    "2.01": "Completion of Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition",
    "2.03": "Creation of a Direct Financial Obligation",
    "2.05": "Costs Associated with Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.01": "Notice of Delisting or Listing Rule Failure",
    "3.02": "Unregistered Sales of Equity Securities",
    "4.02": "Non-Reliance on Previously Issued Financial Statements",
    "5.02": "Departure or Election of Directors or Officers",
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}


async def _get_json(url: str, timeout: float = 20.0) -> Any | None:
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=10.0),
            headers=HEADERS,
            follow_redirects=True,
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.json()
    except Exception as exc:  # pragma: no cover - network dependent
        log.warning("SEC request failed for %s: %s", url, exc)
        return None


async def cik_for(symbol: str) -> int | None:
    cached = cache.get("sec:company-tickers")
    if cached is None:
        payload = await _get_json(TICKERS_URL)
        if not payload:
            return None
        mapping = {
            str(item.get("ticker") or "").upper(): int(item.get("cik_str"))
            for item in payload.values()
            if item.get("ticker") and item.get("cik_str")
        }
        cache.set("sec:company-tickers", mapping, ttl=86_400)
        cached = mapping
    for candidate in profile_candidates(symbol):
        cik = (cached or {}).get(candidate.upper())
        if cik:
            return cik
    return None


def _rows(
    facts: dict[str, Any],
    taxonomy: str,
    tags: Iterable[str],
    unit: str = "USD",
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    namespace = facts.get(taxonomy) or {}
    for tag in tags:
        node = namespace.get(tag) or {}
        units = node.get("units") or {}
        rows = units.get(unit) or []
        for row in rows:
            if row.get("val") is None:
                continue
            out.append({**row, "_tag": tag})
    return out


def _duration_days(row: dict[str, Any]) -> int | None:
    start = row.get("start")
    end = row.get("end")
    if not start or not end:
        return None
    try:
        return (date.fromisoformat(str(end)[:10]) - date.fromisoformat(str(start)[:10])).days
    except ValueError:
        return None


def _annual_rows(rows: list[dict[str, Any]], duration: bool) -> list[dict[str, Any]]:
    filtered = []
    for row in rows:
        if row.get("form") != "10-K":
            continue
        if duration:
            days = _duration_days(row)
            if days is not None and days < 300:
                continue
        filtered.append(row)
    return filtered


def _series(
    facts: dict[str, Any],
    taxonomy: str,
    tags: Iterable[str],
    *,
    unit: str = "USD",
    annual: bool = True,
    duration: bool = True,
) -> list[float]:
    rows = _rows(facts, taxonomy, tags, unit=unit)
    if annual:
        annual_rows = _annual_rows(rows, duration=duration)
        if annual_rows:
            rows = annual_rows
    by_end: dict[str, dict[str, Any]] = {}
    for row in rows:
        end = str(row.get("end") or "")[:10]
        if not end:
            continue
        existing = by_end.get(end)
        if existing is None or str(row.get("filed") or "") >= str(existing.get("filed") or ""):
            by_end[end] = row
    ordered = [by_end[end] for end in sorted(by_end)]
    return [float(row["val"]) for row in ordered if safe_float(row.get("val")) is not None]


def _latest(
    facts: dict[str, Any],
    taxonomy: str,
    tags: Iterable[str],
    *,
    unit: str = "USD",
    annual: bool = True,
    duration: bool = True,
) -> float | None:
    values = _series(
        facts,
        taxonomy,
        tags,
        unit=unit,
        annual=annual,
        duration=duration,
    )
    return values[-1] if values else None


def _margin(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


async def fetch_fundamentals(symbol: str) -> dict[str, Any] | None:
    cik = await cik_for(symbol)
    if cik is None:
        return None
    key = f"sec:facts:{cik}"
    payload = cache.get(key)
    if payload is None:
        payload = await _get_json(FACTS_URL.format(cik=cik))
        if payload:
            cache.set(key, payload, ttl=21_600)
    if not payload:
        return None

    facts = payload.get("facts") or {}
    us_gaap = facts.get("us-gaap") or {}
    dei = facts.get("dei") or {}
    wrapped = {"us-gaap": us_gaap, "dei": dei}

    revenue_series = _series(wrapped, "us-gaap", REVENUE_TAGS)
    net_income_series = _series(wrapped, "us-gaap", NET_INCOME_TAGS)
    revenue = revenue_series[-1] if revenue_series else None
    net_income = net_income_series[-1] if net_income_series else None
    revenue_growth = None
    if len(revenue_series) >= 2 and revenue_series[-2] > 0:
        revenue_growth = revenue_series[-1] / revenue_series[-2] - 1
    earnings_growth = None
    if len(net_income_series) >= 2 and net_income_series[-2] > 0:
        earnings_growth = net_income_series[-1] / net_income_series[-2] - 1

    gross_profit = _latest(wrapped, "us-gaap", ("GrossProfit",))
    operating_income = _latest(wrapped, "us-gaap", ("OperatingIncomeLoss",))
    assets = _latest(wrapped, "us-gaap", ("Assets",), annual=False, duration=False)
    equity = _latest(wrapped, "us-gaap", EQUITY_TAGS, annual=False, duration=False)
    cash = _latest(wrapped, "us-gaap", CASH_TAGS, annual=False, duration=False)
    cfo = _latest(wrapped, "us-gaap", CFO_TAGS)
    capex = _latest(wrapped, "us-gaap", CAPEX_TAGS)
    shares = _latest(
        wrapped,
        "dei",
        ("EntityCommonStockSharesOutstanding",),
        unit="shares",
        annual=False,
        duration=False,
    )
    if shares is None:
        shares = _latest(
            wrapped,
            "us-gaap",
            ("CommonStockSharesOutstanding", "CommonStockSharesIssued"),
            unit="shares",
            annual=False,
            duration=False,
        )

    debt_noncurrent = _latest(
        wrapped,
        "us-gaap",
        ("LongTermDebtNoncurrent",),
        annual=False,
        duration=False,
    )
    debt_current = _latest(
        wrapped,
        "us-gaap",
        ("LongTermDebtCurrent",),
        annual=False,
        duration=False,
    )
    if debt_noncurrent is not None or debt_current is not None:
        total_debt = (debt_noncurrent or 0.0) + (debt_current or 0.0)
    else:
        total_debt = _latest(
            wrapped,
            "us-gaap",
            ("LongTermDebt", "DebtInstrumentCarryingAmount"),
            annual=False,
            duration=False,
        )

    free_cashflow = cfo - capex if cfo is not None and capex is not None else None
    book_value = equity / shares if equity is not None and shares else None
    eps = net_income / shares if net_income is not None and shares else None

    return {
        "name": str(payload.get("entityName") or ""),
        "sector": "",
        "industry": "",
        "country": "US",
        "website": "",
        "description": "",
        "logo": "",
        "exchange": "",
        "currency": "USD",
        "recommendation": "",
        "employees": None,
        "analyst_count": None,
        "market_cap": None,
        "enterprise_value": None,
        "pe_ttm": None,
        "forward_pe": None,
        "peg": None,
        "pb": None,
        "ps": None,
        "dividend_yield": None,
        "beta": None,
        "eps_ttm": eps,
        "eps_forward": None,
        "revenue_ttm": revenue,
        "revenue_growth": revenue_growth,
        "earnings_growth": earnings_growth,
        "gross_margin": _margin(gross_profit, revenue),
        "operating_margin": _margin(operating_income, revenue),
        "profit_margin": _margin(net_income, revenue),
        "roe": _margin(net_income, equity),
        "roa": _margin(net_income, assets),
        "debt_to_equity": _margin(total_debt, equity),
        "current_ratio": None,
        "free_cashflow": free_cashflow,
        "target_mean": None,
        "target_high": None,
        "target_low": None,
        "fifty_two_week_high": None,
        "fifty_two_week_low": None,
        "shares_outstanding": shares,
        "float_shares": None,
        "price": None,
        "book_value": book_value,
        "total_debt": total_debt,
        "total_cash": cash,
        "net_income": net_income,
        "total_equity": equity,
        "fcf_yield": None,
    }


def _row_value(block: dict[str, Any], key: str, index: int, default: Any = "") -> Any:
    values = block.get(key) or []
    return values[index] if index < len(values) else default


def _item_codes(raw: Any) -> set[str]:
    return {part.strip() for part in str(raw or "").split(",") if part.strip()}


def _event_for_items(items: set[str]) -> str:
    if "2.02" in items:
        return "earnings"
    if items & {"1.01", "2.01"}:
        return "ma"
    if items & {"1.03", "3.01", "4.02"}:
        return "legal"
    return "general"


def _item_label(items: set[str]) -> str:
    for code in ("2.02", "2.01", "1.01", "1.03", "4.02", "5.02", "7.01", "8.01", "9.01"):
        if code in items:
            return SEC_ITEM_LABELS[code]
    return ""


async def submissions_for(symbol: str) -> dict[str, Any] | None:
    cik = await cik_for(symbol)
    if cik is None:
        return None
    key = f"sec:submissions:{cik}"
    payload = cache.get(key)
    if payload is None:
        payload = await _get_json(SUBMISSIONS_URL.format(cik=cik))
        if payload:
            cache.set(key, payload, ttl=21_600)
    return payload


def _submission_blocks(payload: dict[str, Any]) -> list[dict[str, Any]]:
    filings = payload.get("filings") or {}
    blocks = []
    recent = filings.get("recent")
    if isinstance(recent, dict):
        blocks.append(recent)
    return blocks


async def _all_submission_blocks(payload: dict[str, Any], since: date, until: date) -> list[dict[str, Any]]:
    blocks = _submission_blocks(payload)
    for entry in (payload.get("filings") or {}).get("files") or []:
        name = str(entry.get("name") or "")
        if not name:
            continue
        try:
            start = date.fromisoformat(str(entry.get("filingFrom") or "")[:10])
            end = date.fromisoformat(str(entry.get("filingTo") or "")[:10])
        except ValueError:
            continue
        if end < since or start > until:
            continue
        extra = await _get_json(SUBMISSIONS_FILE_URL.format(name=name))
        if isinstance(extra, dict):
            blocks.append(extra)
    return blocks


def _filing_datetime(block: dict[str, Any], index: int) -> datetime | None:
    accepted = str(_row_value(block, "acceptanceDateTime", index, "") or "")
    if accepted:
        try:
            parsed = datetime.fromisoformat(accepted.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            pass
    filed = str(_row_value(block, "filingDate", index, "") or "")
    if filed:
        try:
            return datetime.combine(date.fromisoformat(filed[:10]), time(21, 30))
        except ValueError:
            pass
    return None


async def fetch_8k_filings(
    symbol: str,
    since: date,
    until: date | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    payload = await submissions_for(symbol)
    if not payload:
        return []
    cik = await cik_for(symbol)
    if cik is None:
        return []
    until = until or date.today()
    blocks = await _all_submission_blocks(payload, since, until)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for block in blocks:
        forms = block.get("form") or []
        for index, form in enumerate(forms):
            if not str(form).startswith("8-K"):
                continue
            accession = str(_row_value(block, "accessionNumber", index, "") or "")
            if not accession or accession in seen:
                continue
            filing_date_text = str(_row_value(block, "filingDate", index, "") or "")
            try:
                filing_date = date.fromisoformat(filing_date_text[:10])
            except ValueError:
                continue
            if filing_date < since or filing_date > until:
                continue
            published = _filing_datetime(block, index)
            if published is None:
                continue
            items_raw = str(_row_value(block, "items", index, "") or "")
            items = _item_codes(items_raw)
            event = _event_for_items(items)
            label = _item_label(items)
            document = str(_row_value(block, "primaryDocument", index, "") or "")
            accession_clean = accession.replace("-", "")
            url = (
                FILING_DOC_URL.format(cik=cik, accession=accession_clean, document=document)
                if document
                else FILING_INDEX_URL.format(cik=cik, accession=accession_clean)
            )
            description = str(_row_value(block, "primaryDocDescription", index, "") or "")
            headline = f"8-K · {label}" if label else f"8-K filing · {str(form)}"
            rows.append(
                {
                    "id": f"sec:{accession}",
                    "headline": headline,
                    "summary": f"SEC Form {form} filed {filing_date.isoformat()}; items {items_raw or 'none'}. {description}".strip(),
                    "url": url,
                    "image_url": "",
                    "source": "SEC EDGAR",
                    "published_at": published,
                    "available_at": None,
                    "sentiment": 0.0,
                    "sentiment_label": "neutral",
                    "novelty": 0.5,
                    "event_type": event,
                    "importance": 0.65 if event in ("earnings", "ma", "legal") else 0.45,
                    "raw_json": {
                        "accession": accession,
                        "form": str(form),
                        "filing_date": filing_date.isoformat(),
                        "report_date": str(_row_value(block, "reportDate", index, "") or ""),
                        "items": items_raw,
                        "primary_document": document,
                        "primary_doc_description": description,
                    },
                    "symbols": [symbol.upper()],
                }
            )
            seen.add(accession)
    rows.sort(key=lambda item: item["published_at"], reverse=True)
    if limit > 0:
        rows = rows[:limit]
    rows.reverse()
    return rows


async def list_filings(
    symbol: str,
    limit: int = 20,
    form: str | None = None,
) -> list[dict[str, Any]]:
    """Return recent SEC filings for a symbol from the submissions endpoint."""
    payload = await submissions_for(symbol)
    if not payload:
        return []
    cik = await cik_for(symbol)
    if cik is None:
        return []

    filings: list[dict[str, Any]] = []
    seen: set[str] = set()

    blocks = _submission_blocks(payload)
    for block in blocks:
        forms = block.get("form") or []
        for index, filing_form in enumerate(forms):
            # "10-K" also matches amendments such as "10-K/A".
            if form and str(filing_form) != form and not str(filing_form).startswith(f"{form}/"):
                continue
            accession = str(_row_value(block, "accessionNumber", index, "") or "")
            if not accession or accession in seen:
                continue
            seen.add(accession)
            filing_date = str(_row_value(block, "filingDate", index, "") or "")
            report_date = str(_row_value(block, "reportDate", index, "") or "")
            primary_doc = str(_row_value(block, "primaryDocument", index, "") or "")
            description = str(_row_value(block, "primaryDocDescription", index, "") or "")
            accession_clean = accession.replace("-", "")
            if primary_doc:
                doc_url = FILING_DOC_URL.format(cik=cik, accession=accession_clean, document=primary_doc)
            else:
                doc_url = FILING_INDEX_URL.format(cik=cik, accession=accession_clean)
            filings.append({
                "form": str(filing_form),
                "filingDate": filing_date,
                "reportDate": report_date,
                "primaryDocument": primary_doc,
                "description": description,
                "url": doc_url,
                "accessionNumber": accession,
            })
            if len(filings) >= limit:
                break
        if len(filings) >= limit:
            break

    return filings


# ---------------------------------------------------------------- EDGAR full-text search

EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
EFTS_PAGE_SIZE = 100  # EFTS returns at most 100 hits per request


async def _efts_request(params: dict[str, str]) -> dict[str, Any]:
    """Raw EDGAR full-text search call. Raises on HTTP/JSON errors."""
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=10.0),
        headers=HEADERS,
        follow_redirects=True,
    ) as client:
        response = await client.get(EFTS_URL, params=params)
        response.raise_for_status()
        return response.json()


def _efts_company(display_name: str) -> tuple[str, str]:
    """'Apple Inc.  (AAPL)  (CIK 0000320193)' -> ('Apple Inc.', 'AAPL')."""
    import re  # noqa: PLC0415

    text = re.sub(r"\s*\(CIK\s*\d+\)\s*$", "", display_name or "").strip()
    match = re.search(r"\s*\(([A-Z0-9.\-, ]+)\)\s*$", text)
    ticker = ""
    if match:
        ticker = match.group(1).split(",")[0].strip()
        text = text[: match.start()].strip()
    return text, ticker


def _efts_hit(hit: dict[str, Any]) -> dict[str, Any] | None:
    source = hit.get("_source") or {}
    hit_id = str(hit.get("_id") or "")
    adsh = str(source.get("adsh") or hit_id.split(":", 1)[0])
    filename = hit_id.split(":", 1)[1] if ":" in hit_id else ""
    ciks = source.get("ciks") or []
    try:
        cik = int(str(ciks[0])) if ciks else None
    except ValueError:
        cik = None
    if not adsh or cik is None:
        return None
    adsh_clean = adsh.replace("-", "")
    if filename:
        url = FILING_DOC_URL.format(cik=cik, accession=adsh_clean, document=filename)
    else:
        url = FILING_INDEX_URL.format(cik=cik, accession=adsh_clean)
    names = source.get("display_names") or []
    company, ticker = _efts_company(str(names[0])) if names else ("", "")
    root_forms = source.get("root_forms") or []
    snippet = None
    highlight = hit.get("highlight") or {}
    if isinstance(highlight, dict):
        fragments = [frag for values in highlight.values() for frag in (values or [])]
        snippet = " ... ".join(str(f) for f in fragments[:2]) or None
    return {
        "form": str(source.get("form") or (root_forms[0] if root_forms else "")),
        "root_form": str(root_forms[0]) if root_forms else "",
        "filed": str(source.get("file_date") or ""),
        "period_ending": source.get("period_ending") or None,
        "company": company,
        "ticker": ticker,
        "cik": cik,
        "accession": adsh,
        "file_type": str(source.get("file_type") or ""),
        "description": str(source.get("file_description") or ""),
        "url": url,
        "snippet": snippet,
    }


async def full_text_search(
    query: str,
    forms: list[str] | str | None = None,
    start: str | date | None = None,
    end: str | date | None = None,
    ciks: list[int | str] | int | str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Search EDGAR full text (filings since 2001) via efts.sec.gov."""
    query = (query or "").strip()
    result: dict[str, Any] = {"query": query, "hits": [], "total": 0}
    if not query:
        result["error"] = "empty query"
        return result
    limit = max(1, min(int(limit or 20), EFTS_PAGE_SIZE))

    if isinstance(forms, str):
        forms = [forms]
    form_list = sorted({f.strip().upper() for f in (forms or []) if f and f.strip()})
    if ciks is not None and not isinstance(ciks, (list, tuple, set)):
        ciks = [ciks]
    cik_list = sorted({f"{int(str(c)):010d}" for c in (ciks or []) if str(c).strip().isdigit()})
    start_s = start.isoformat() if isinstance(start, date) else (start or None)
    end_s = end.isoformat() if isinstance(end, date) else (end or None)

    params: dict[str, str] = {"q": query}
    if form_list:
        params["forms"] = ",".join(form_list)
    if cik_list:
        params["ciks"] = ",".join(cik_list)
    if start_s or end_s:
        params["dateRange"] = "custom"
        params["startdt"] = start_s or "2001-01-01"
        params["enddt"] = end_s or date.today().isoformat()

    key = "sec:efts:" + "&".join(f"{k}={v}" for k, v in sorted(params.items())) + f"#{limit}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    try:
        payload = await _efts_request(params)
    except Exception as exc:
        log.warning("EDGAR full-text search failed: %s", exc)
        result["error"] = f"EDGAR full-text search failed: {exc.__class__.__name__}"
        return result

    hits_block = (payload or {}).get("hits") or {}
    total = hits_block.get("total")
    if isinstance(total, dict):
        total = total.get("value")
    hits = []
    for hit in hits_block.get("hits") or []:
        mapped = _efts_hit(hit)
        if mapped:
            hits.append(mapped)
        if len(hits) >= limit:
            break
    result["hits"] = hits
    result["total"] = int(total) if isinstance(total, (int, float)) else len(hits)
    cache.set(key, result, ttl=3_600)
    return result
