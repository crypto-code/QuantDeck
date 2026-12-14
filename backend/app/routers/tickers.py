from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user, get_optional_user
from app.models import FundamentalSnapshot, Insight, PredictionCache, Ticker, User
from app.ml.features import technicals
from app.services import bars, fundamentals, insights as insights_service
from app.services import news as news_service
from app.services import options as options_service
from app.services import peers as peers_service
from app.services import ownership as ownership_service
from app.services import sec_edgar
from app.services.assets import ensure_ticker, search_tickers
from app.services.onboarding import get_status, start_onboarding
from app.services.predictions import get_predictions
from app.services.quotes import get_quote
from app.services.symbols import canonical, is_valid_symbol
from app.utils import iso

router = APIRouter(prefix="/api/tickers", tags=["tickers"])


@router.get("/search")
async def search(
    q: str = Query(..., min_length=1),
    limit: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return {"items": await search_tickers(session, q, limit=limit)}


@router.get("/sync-status")
async def sync_status(
    symbols: str = Query(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol_list = [canonical(s) for s in symbols.split(",") if s.strip()]
    if not symbol_list:
        return {"items": []}
    items = [await get_status(session, symbol) for symbol in symbol_list]
    return {"items": items}


@router.get("/{symbol}")
async def summary(
    symbol: str,
    session: AsyncSession = Depends(get_session),
    user: User | None = Depends(get_optional_user),
) -> dict:
    symbol = canonical(symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid symbol")
    ticker = await ensure_ticker(session, symbol)
    quote = await get_quote(session, symbol)
    sync = await get_status(session, symbol)
    bars_payload = await bars.read_bars(session, symbol, "1d", limit=60)
    prediction = (
        await session.execute(
            select(PredictionCache).where(
                PredictionCache.symbol == symbol, PredictionCache.horizon == 5
            )
        )
    ).scalar_one_or_none()
    sparkline = [
        {"date": bar["date"], "close": bar["close"]} for bar in bars_payload[-30:]
    ]
    return {
        "symbol": symbol,
        "name": ticker.name if ticker else symbol,
        "sector": ticker.sector if ticker else "",
        "industry": ticker.industry if ticker else "",
        "exchange": ticker.exchange if ticker else "",
        "quote": quote,
        "sync": sync,
        "sparkline": sparkline,
        "prediction": prediction.payload_json if prediction else None,
    }


@router.get("/{symbol}/profile")
async def profile(symbol: str, session: AsyncSession = Depends(get_session)) -> dict:
    symbol = canonical(symbol)
    ticker = await ensure_ticker(session, symbol)
    data = await fundamentals.get_fundamentals(session, symbol)
    return {
        "symbol": symbol,
        "name": data.get("name") or (ticker.name if ticker else symbol),
        "sector": data.get("sector") or (ticker.sector if ticker else ""),
        "industry": data.get("industry") or (ticker.industry if ticker else ""),
        "exchange": ticker.exchange if ticker else "",
        "description": data.get("description", ""),
        "website": data.get("website", ""),
        "country": data.get("country", ""),
        "employees": data.get("employees"),
        "logo": data.get("logo") or (ticker.logo if ticker else ""),
    }


@router.get("/{symbol}/quote")
async def quote(symbol: str, session: AsyncSession = Depends(get_session)) -> dict:
    symbol = canonical(symbol)
    payload = await get_quote(session, symbol)
    if payload is None:
        raise HTTPException(status_code=404, detail="Quote unavailable")
    return payload


@router.get("/{symbol}/bars")
async def bars_endpoint(
    symbol: str,
    timeframe: str = Query(default="1d"),
    limit: int = Query(default=1500, ge=10, le=20000),
    refresh: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)

    if refresh:
        if timeframe == "1d":
            await bars.ensure_daily_bars(session, symbol, years=20, force=True)
        else:
            await bars.ensure_intraday_bars(session, symbol, timeframe, days=30, force=True)
        rows = await bars.read_bars(session, symbol, timeframe, limit=limit)
        return {"symbol": symbol, "timeframe": timeframe, "bars": rows, "count": len(rows)}

    rows = await bars.read_bars(session, symbol, timeframe, limit=limit)
    if rows:
        bars.schedule_refresh(symbol, timeframe)
        return {"symbol": symbol, "timeframe": timeframe, "bars": rows, "count": len(rows)}

    # Cold start: fetch inline then read
    if timeframe == "1d":
        await bars.ensure_daily_bars(session, symbol, years=20, force=False)
    else:
        await bars.ensure_intraday_bars(session, symbol, timeframe, days=30, force=False)
    rows = await bars.read_bars(session, symbol, timeframe, limit=limit)
    return {"symbol": symbol, "timeframe": timeframe, "bars": rows, "count": len(rows)}


@router.get("/{symbol}/technicals")
async def technicals_endpoint(
    symbol: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    frame = await bars.load_daily_frame(session, symbol, years=4)
    if frame.empty:
        raise HTTPException(status_code=404, detail="No price history")
    return {"symbol": symbol, "technicals": technicals(frame)}


@router.get("/{symbol}/fundamentals")
async def fundamentals_endpoint(
    symbol: str,
    refresh: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    return await fundamentals.get_fundamentals(session, symbol, refresh=refresh)


@router.get("/{symbol}/earnings")
async def earnings_endpoint(
    symbol: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    return {"items": await fundamentals.earnings_for(session, symbol)}


@router.get("/{symbol}/news")
async def ticker_news(
    symbol: str,
    limit: int = Query(default=20, ge=1, le=100),
    days: int = Query(default=30, ge=1, le=365),
    session: AsyncSession = Depends(get_session),
    user: User | None = Depends(get_optional_user),
) -> dict:
    symbol = canonical(symbol)
    return await news_service.list_news(
        session,
        user_id=user.id if user else None,
        symbols=[symbol],
        limit=limit,
        days=days,
    )


@router.get("/{symbol}/signals")
async def signals_endpoint(
    symbol: str,
    days: int = Query(default=90, ge=5, le=365),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    from app.services.insights import _signal_history

    return {"symbol": symbol, "items": await _signal_history(session, symbol, days=days)}


@router.get("/{symbol}/insights")
async def insights_endpoint(
    symbol: str,
    refresh: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    return await insights_service.get_insights(session, symbol, refresh=refresh)


@router.get("/{symbol}/predictions")
async def predictions_endpoint(
    symbol: str,
    horizons: str = Query(default="1,5,10"),
    force: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    try:
        requested = [int(h) for h in horizons.split(",") if h.strip()][:3]
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid horizons")
    result = await get_predictions(session, symbol, requested, force=force)
    return {"symbol": symbol, "items": result}


@router.post("/{symbol}/sync", status_code=202)
async def trigger_sync(
    symbol: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid symbol")
    await ensure_ticker(session, symbol)
    start_onboarding(symbol)
    return {"symbol": symbol, "status": await get_status(session, symbol)}


@router.get("/{symbol}/sync-status")
async def single_sync_status(
    symbol: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await get_status(session, canonical(symbol))


@router.get("/{symbol}/options")
async def options_endpoint(
    symbol: str,
    expiry: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid symbol")
    snap = await session.get(FundamentalSnapshot, symbol)
    q = (snap.payload_json or {}).get("dividend_yield") if snap else None
    q = q if isinstance(q, (int, float)) else None
    return await options_service.get_options(symbol, expiry=expiry, dividend_yield=q)


@router.get("/{symbol}/peers")
async def peers_endpoint(
    symbol: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid symbol")
    return await peers_service.get_peers(session, symbol)


@router.get("/{symbol}/ownership")
async def ownership_endpoint(
    symbol: str,
    user: User = Depends(get_current_user),
) -> dict:
    symbol = canonical(symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid symbol")
    return await ownership_service.get_ownership(symbol)


@router.get("/{symbol}/filings")
async def filings_endpoint(
    symbol: str,
    limit: int = Query(default=20, ge=1, le=100),
    form: str | None = Query(default=None),
    user: User = Depends(get_current_user),
) -> dict:
    symbol = canonical(symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid symbol")
    items = await sec_edgar.list_filings(symbol, limit=limit, form=form)
    return {"symbol": symbol, "filings": items, "count": len(items)}
