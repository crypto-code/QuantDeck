from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user
from app.models import User
from app.services import portfolio as portfolio_service
from app.services.symbols import canonical, is_valid_symbol
from app.utils import iso

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


class PositionAdd(BaseModel):
    symbol: str
    shares: float
    cost_basis: float
    notes: str = ""
    portfolio_id: int | None = None


class PortfolioIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class CsvImport(BaseModel):
    csv: str = Field(max_length=2_000_000)
    portfolio_id: int | None = None
    replace: bool = False
    dry_run: bool = True


class AlpacaImport(BaseModel):
    portfolio_id: int | None = None
    replace: bool = False
    dry_run: bool = True


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail="Portfolio not found")


# -- portfolios ---------------------------------------------------------------

@router.get("/portfolios")
async def list_portfolios(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    items = await portfolio_service.list_portfolios(session, user.id)
    return {"portfolios": items, "count": len(items)}


@router.post("/portfolios", status_code=201)
async def create_portfolio(
    payload: PortfolioIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    pf = await portfolio_service.create_portfolio(session, user.id, payload.name.strip())
    return {"id": pf.id, "name": pf.name, "positions": 0, "created_at": iso(pf.created_at)}


@router.patch("/portfolios/{portfolio_id}")
async def rename_portfolio(
    portfolio_id: int,
    payload: PortfolioIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        pf = await portfolio_service.rename_portfolio(session, user.id, portfolio_id, payload.name.strip())
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc
    return {"id": pf.id, "name": pf.name}


@router.delete("/portfolios/{portfolio_id}")
async def delete_portfolio(
    portfolio_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        await portfolio_service.delete_portfolio(session, user.id, portfolio_id)
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "id": portfolio_id}


@router.get("/risk")
async def portfolio_risk(
    portfolio_id: int | None = Query(default=None),
    conf: float = Query(default=0.95, ge=0.8, le=0.995),
    horizon_days: int = Query(default=1, ge=1, le=20),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        return await portfolio_service.portfolio_risk(session, user.id, portfolio_id, conf, horizon_days)
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc


@router.get("/{portfolio_id}/risk")
async def portfolio_risk_by_id(
    portfolio_id: int,
    conf: float = Query(default=0.95, ge=0.8, le=0.995),
    horizon_days: int = Query(default=1, ge=1, le=20),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await portfolio_risk(portfolio_id, conf, horizon_days, user, session)


@router.post("/import/csv")
async def import_csv(
    payload: CsvImport,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    parsed = portfolio_service.parse_positions_csv(payload.csv)
    if not payload.dry_run and parsed["errors"]:
        raise HTTPException(status_code=400, detail={"message": "Fix the CSV errors first", "errors": parsed["errors"]})
    try:
        result = await portfolio_service.import_positions(
            session, user.id, parsed["rows"], payload.portfolio_id, payload.replace, payload.dry_run
        )
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc
    return {**result, "errors": parsed["errors"], "source": "csv"}


@router.post("/import/alpaca")
async def import_alpaca(
    payload: AlpacaImport,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    from app.services import alpaca

    try:
        raw = await alpaca.get_positions()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Alpaca positions unavailable: {exc.__class__.__name__}") from exc
    rows = portfolio_service.alpaca_rows(raw)
    try:
        result = await portfolio_service.import_positions(
            session, user.id, rows, payload.portfolio_id, payload.replace, payload.dry_run
        )
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc
    return {**result, "errors": [], "source": "alpaca-paper"}


class PositionUpdate(BaseModel):
    shares: float | None = None
    cost_basis: float | None = None
    notes: str | None = None


# -- positions (scoped to ?portfolio_id=, default = the user's first portfolio) --

@router.get("")
async def list_positions(
    portfolio_id: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        positions = await portfolio_service.list_positions(session, user.id, portfolio_id)
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc
    return {"positions": positions, "count": len(positions)}


@router.get("/summary")
async def summary(
    portfolio_id: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    try:
        return await portfolio_service.portfolio_summary(session, user.id, portfolio_id)
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc


@router.post("", status_code=201)
async def add_position(
    payload: PositionAdd,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    symbol = canonical(payload.symbol)
    if not is_valid_symbol(symbol):
        raise HTTPException(status_code=400, detail="Invalid ticker symbol")
    if payload.shares <= 0:
        raise HTTPException(status_code=400, detail="shares must be positive")
    if payload.cost_basis < 0:
        raise HTTPException(status_code=400, detail="cost_basis must be non-negative")
    try:
        pos = await portfolio_service.add_position(
            session,
            user_id=user.id,
            symbol=symbol,
            shares=payload.shares,
            cost_basis=payload.cost_basis,
            notes=payload.notes,
            portfolio_id=payload.portfolio_id,
        )
    except portfolio_service.PortfolioNotFound as exc:
        raise _not_found(exc) from exc
    return {"id": pos.id, "symbol": pos.symbol, "shares": pos.shares, "cost_basis": pos.cost_basis}


@router.patch("/{position_id}")
async def update_position(
    position_id: int,
    payload: PositionUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    updates: dict[str, Any] = {}
    if payload.shares is not None:
        if payload.shares <= 0:
            raise HTTPException(status_code=400, detail="shares must be positive")
        updates["shares"] = payload.shares
    if payload.cost_basis is not None:
        if payload.cost_basis < 0:
            raise HTTPException(status_code=400, detail="cost_basis must be non-negative")
        updates["cost_basis"] = payload.cost_basis
    if payload.notes is not None:
        updates["notes"] = payload.notes
    pos = await portfolio_service.update_position(session, user.id, position_id, **updates)
    if pos is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return {"id": pos.id, "symbol": pos.symbol, "shares": pos.shares, "cost_basis": pos.cost_basis}


@router.delete("/{position_id}")
async def delete_position(
    position_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    deleted = await portfolio_service.delete_position(session, user.id, position_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Position not found")
    return {"ok": True, "id": position_id}
