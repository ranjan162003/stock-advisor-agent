"""Expose the candidate lists (built-in stocks, NSE indices) and a per-stock data preview."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.analysis.stock_snapshot_builder import build_stock_snapshots
from app.core.app_exceptions import InvalidRequestError, MarketDataError
from app.core.app_settings import get_settings
from app.data_sources.default_stock_universe import DEFAULT_NSE_UNIVERSE, normalize_ticker
from app.data_sources.nse_index_catalog import (
    NSE_INDEX_BY_ID,
    NSE_INDICES,
    bundled_index_size,
    get_index_constituents,
)
from app.db.database_session import get_db_session
from app.schemas.market_data_schemas import StockIndexInfo, StockSnapshot, UniverseStock

router = APIRouter(prefix="/stocks", tags=["stocks"])


@router.get("/default-universe", response_model=list[UniverseStock])
def read_default_universe() -> list[UniverseStock]:
    return DEFAULT_NSE_UNIVERSE


@router.get("/indices", response_model=list[StockIndexInfo])
def read_stock_indices() -> list[StockIndexInfo]:
    """Indices you can draw candidates from; sizes are from the bundled lists (close to live)."""
    return [
        StockIndexInfo(id=index.id, name=index.name, category=index.category, size=bundled_index_size(index.id))
        for index in NSE_INDICES
    ]


@router.get("/indices/{index_id}/constituents", response_model=list[UniverseStock])
def read_index_constituents(index_id: str) -> list[UniverseStock]:
    if index_id not in NSE_INDEX_BY_ID:
        raise InvalidRequestError(f"Unknown index: {index_id}")
    settings = get_settings()
    return get_index_constituents(
        index_id, live_fetch=settings.nse_index_live_fetch, cache_hours=settings.nse_index_cache_hours
    )


@router.get("/{ticker}/snapshot", response_model=StockSnapshot)
def read_stock_snapshot(ticker: str, session: Session = Depends(get_db_session)) -> StockSnapshot:
    try:
        normalized = normalize_ticker(ticker)
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from exc
    result = build_stock_snapshots(session, [normalized], get_settings())
    if not result.snapshots:
        raise MarketDataError(result.skipped.get(normalized, f"No data found for {normalized}."))
    return result.snapshots[0]
