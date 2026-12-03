"""Decide which stocks and funds a recommendation considers: NSE indices, watchlist, or custom."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.app_exceptions import InvalidRequestError
from app.core.app_settings import get_settings
from app.data_sources.default_fund_universe import DEFAULT_FUND_UNIVERSE
from app.data_sources.default_stock_universe import normalize_ticker
from app.data_sources.nse_index_catalog import DEFAULT_INDEX_IDS, NSE_INDEX_BY_ID, combine_index_constituents
from app.db.repositories.watchlist_fund_repository import list_watchlist_funds
from app.db.repositories.watchlist_repository import list_watchlist_tickers
from app.schemas.market_data_schemas import UniverseStock
from app.schemas.recommendation_schemas import AssetMix, RecommendationRequest, StockUniverseSource


@dataclass
class StockUniverse:
    tickers: list[str]
    label: str
    # Names and sectors we already know (from an index list), keyed by ticker.
    known: dict[str, UniverseStock] = field(default_factory=dict)
    # False when the user picked sector indices only: then one sector is the point.
    diversify_sectors: bool = True


def resolve_candidate_stocks(session: Session, request: RecommendationRequest) -> StockUniverse:
    known: dict[str, UniverseStock] = {}
    diversify_sectors = True
    if request.universe_source is StockUniverseSource.WATCHLIST:
        tickers = [entry.ticker for entry in list_watchlist_tickers(session)]
        if not tickers:
            raise InvalidRequestError("Your stock watchlist is empty — add some stocks or pick an NSE index.")
        label = "your watchlist"
    elif request.universe_source is StockUniverseSource.CUSTOM:
        try:
            tickers = [normalize_ticker(t) for t in request.custom_tickers if t.strip()]
        except ValueError as exc:
            raise InvalidRequestError(str(exc)) from exc
        label = "your custom list"
    else:  # INDEX, or DEFAULT which is NIFTY 100
        index_ids = request.index_ids if request.universe_source is StockUniverseSource.INDEX else DEFAULT_INDEX_IDS
        settings = get_settings()
        stocks = combine_index_constituents(
            index_ids, live_fetch=settings.nse_index_live_fetch, cache_hours=settings.nse_index_cache_hours
        )
        tickers = [stock.ticker for stock in stocks]
        known = {stock.ticker: stock for stock in stocks}
        label = " + ".join(NSE_INDEX_BY_ID[i].name for i in index_ids)
        diversify_sectors = any(NSE_INDEX_BY_ID[i].category != "sector" for i in index_ids)

    unique_tickers = list(dict.fromkeys(tickers))
    if len(unique_tickers) < 2:
        raise InvalidRequestError("Give the agent at least 2 stocks to choose between.")
    return StockUniverse(tickers=unique_tickers, label=label, known=known, diversify_sectors=diversify_sectors)


def resolve_candidate_fund_codes(session: Session, request: RecommendationRequest) -> list[int]:
    """Watchlist funds when the watchlist is chosen, otherwise the built-in fund list.

    Custom lists hold stock tickers only, so a mixed request with a custom stock
    list still draws its funds from the built-in list.
    """
    if request.universe_source is StockUniverseSource.WATCHLIST:
        codes = [entry.scheme_code for entry in list_watchlist_funds(session)]
        if len(codes) < (2 if request.asset_mix is AssetMix.MUTUAL_FUNDS else 1):
            raise InvalidRequestError("Add mutual funds to your watchlist first, or use the built-in fund list.")
        return codes
    return [fund.scheme_code for fund in DEFAULT_FUND_UNIVERSE]
