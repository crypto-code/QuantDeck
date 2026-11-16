from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user
from app.models import User
from app.services import earnings as earnings_service
from app.services import fundamentals, sec_edgar
from app.services import summarize as summarize_service
from app.services.symbols import canonical, is_valid_symbol

router = APIRouter(tags=["research"])


def _symbol(symbol: str) -> str:
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid symbol")
    return canonical(symbol)


def _date(value: str | None, name: str) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {name} date (YYYY-MM-DD)") from exc


@router.get("/api/tickers/{symbol}/earnings/detail")
async def ticker_earnings(
    symbol: str,
    days: int = Query(default=120, ge=7, le=730),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    symbol = _symbol(symbol)
    data = dict(await earnings_service.get_earnings(symbol))
    data["revision_history"] = await earnings_service.revision_history(session, symbol, days=days)
    # Legacy shape (DB-backed EarningsEvent rows) kept so existing clients of this path keep working.
    data["items"] = await fundamentals.earnings_for(session, symbol)
    return data


@router.get("/api/filings/search")
async def filings_search(
    q: str = Query(..., min_length=1, max_length=300),
    forms: str = Query(default=""),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
) -> dict:
    form_list = [f.strip() for f in forms.split(",") if f.strip()]
    ciks = None
    if symbol:
        cik = await sec_edgar.cik_for(_symbol(symbol))
        if cik is None:
            return {"query": q, "hits": [], "total": 0, "error": f"No SEC CIK found for {canonical(symbol)}"}
        ciks = [cik]
    return await sec_edgar.full_text_search(
        q,
        forms=form_list or None,
        start=_date(start, "start"),
        end=_date(end, "end"),
        ciks=ciks,
        limit=limit,
    )


@router.get("/api/filings/summary")
async def filing_summary(
    url: str = Query(..., min_length=8, max_length=2048),
    sentences: int = Query(default=8, ge=1, le=30),
    user: User = Depends(get_current_user),
) -> dict:
    try:
        return await summarize_service.summarize_url(url, sentences=sentences)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch document: {exc.__class__.__name__}") from exc
