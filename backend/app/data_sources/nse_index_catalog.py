"""NSE index constituents (NIFTY 50, 100, 500, Midcap, sector indices...) as candidate stocks.

NSE publishes each index's members as a CSV (Company Name, Industry, Symbol,
Series, ISIN Code). We fetch the live list at most once a day and fall back to
the copy bundled in `nse_indices/` when NSE is unreachable, so the app works
offline and tests never touch the network.
"""
from __future__ import annotations

import csv
import io
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.schemas.market_data_schemas import UniverseStock

logger = logging.getLogger(__name__)

NSE_INDEX_CSV_URL = "https://nsearchives.nseindia.com/content/indices/{file_name}"
BUNDLED_CSV_DIR = Path(__file__).parent / "nse_indices"
# NSE's archive rejects requests without a browser-like User-Agent.
REQUEST_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "text/csv,*/*"}
REQUEST_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class NseIndex:
    id: str
    name: str
    category: str  # "broad" (market-cap based) or "sector"
    file_name: str


NSE_INDICES: list[NseIndex] = [
    NseIndex("NIFTY_50", "NIFTY 50", "broad", "ind_nifty50list.csv"),
    NseIndex("NIFTY_NEXT_50", "NIFTY Next 50", "broad", "ind_niftynext50list.csv"),
    NseIndex("NIFTY_100", "NIFTY 100", "broad", "ind_nifty100list.csv"),
    NseIndex("NIFTY_200", "NIFTY 200", "broad", "ind_nifty200list.csv"),
    NseIndex("NIFTY_500", "NIFTY 500", "broad", "ind_nifty500list.csv"),
    NseIndex("NIFTY_LARGEMIDCAP_250", "NIFTY LargeMidcap 250", "broad", "ind_niftylargemidcap250list.csv"),
    NseIndex("NIFTY_MIDCAP_100", "NIFTY Midcap 100", "broad", "ind_niftymidcap100list.csv"),
    NseIndex("NIFTY_MIDCAP_150", "NIFTY Midcap 150", "broad", "ind_niftymidcap150list.csv"),
    NseIndex("NIFTY_SMALLCAP_100", "NIFTY Smallcap 100", "broad", "ind_niftysmallcap100list.csv"),
    NseIndex("NIFTY_SMALLCAP_250", "NIFTY Smallcap 250", "broad", "ind_niftysmallcap250list.csv"),
    NseIndex("NIFTY_BANK", "NIFTY Bank", "sector", "ind_niftybanklist.csv"),
    NseIndex("NIFTY_PSU_BANK", "NIFTY PSU Bank", "sector", "ind_niftypsubanklist.csv"),
    NseIndex("NIFTY_FINANCIAL_SERVICES", "NIFTY Financial Services", "sector", "ind_niftyfinancelist.csv"),
    NseIndex("NIFTY_IT", "NIFTY IT", "sector", "ind_niftyitlist.csv"),
    NseIndex("NIFTY_PHARMA", "NIFTY Pharma", "sector", "ind_niftypharmalist.csv"),
    NseIndex("NIFTY_HEALTHCARE", "NIFTY Healthcare", "sector", "ind_niftyhealthcarelist.csv"),
    NseIndex("NIFTY_FMCG", "NIFTY FMCG", "sector", "ind_niftyfmcglist.csv"),
    NseIndex("NIFTY_AUTO", "NIFTY Auto", "sector", "ind_niftyautolist.csv"),
    NseIndex("NIFTY_METAL", "NIFTY Metal", "sector", "ind_niftymetallist.csv"),
    NseIndex("NIFTY_ENERGY", "NIFTY Energy", "sector", "ind_niftyenergylist.csv"),
    NseIndex("NIFTY_OIL_GAS", "NIFTY Oil & Gas", "sector", "ind_niftyoilgaslist.csv"),
    NseIndex("NIFTY_REALTY", "NIFTY Realty", "sector", "ind_niftyrealtylist.csv"),
    NseIndex("NIFTY_CONSUMER_DURABLES", "NIFTY Consumer Durables", "sector", "ind_niftyconsumerdurableslist.csv"),
    NseIndex("NIFTY_MEDIA", "NIFTY Media", "sector", "ind_niftymedialist.csv"),
]

NSE_INDEX_BY_ID = {index.id: index for index in NSE_INDICES}
DEFAULT_INDEX_IDS = ["NIFTY_100"]

# index id -> (fetched at, constituents); live lists only, bundled ones are re-read cheaply.
_live_cache: dict[str, tuple[float, list[UniverseStock]]] = {}
_cache_lock = threading.Lock()


def parse_index_csv(text: str) -> list[UniverseStock]:
    """NSE CSV rows -> stocks with Yahoo's `.NS` suffix; the CSV's Industry becomes the sector."""
    stocks: list[UniverseStock] = []
    for row in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        symbol = (row.get("Symbol") or "").strip().upper()
        if not symbol:
            continue
        stocks.append(
            UniverseStock(
                ticker=f"{symbol}.NS",
                company_name=(row.get("Company Name") or symbol).strip(),
                sector=(row.get("Industry") or "Unknown").strip(),
            )
        )
    return stocks


def get_index_constituents(index_id: str, *, live_fetch: bool = True, cache_hours: float = 24) -> list[UniverseStock]:
    """Members of one index: today's live list when reachable, else the bundled copy."""
    index = NSE_INDEX_BY_ID[index_id]
    if live_fetch:
        with _cache_lock:
            cached = _live_cache.get(index_id)
        if cached and time.monotonic() - cached[0] < cache_hours * 3600:
            return cached[1]
        try:
            stocks = parse_index_csv(_download_index_csv(index.file_name))
            if stocks:
                with _cache_lock:
                    _live_cache[index_id] = (time.monotonic(), stocks)
                return stocks
            logger.warning("NSE returned an empty list for %s; using the bundled copy", index.name)
        except Exception as exc:  # network, HTTP or parse errors all mean "use the bundled copy"
            logger.warning("Couldn't fetch %s from NSE (%s); using the bundled copy", index.name, exc)
    return _bundled_constituents(index)


def combine_index_constituents(index_ids: list[str], **options) -> list[UniverseStock]:
    """Members of several indices, in index order, each stock once."""
    by_ticker: dict[str, UniverseStock] = {}
    for index_id in index_ids:
        for stock in get_index_constituents(index_id, **options):
            by_ticker.setdefault(stock.ticker, stock)
    return list(by_ticker.values())


def bundled_index_size(index_id: str) -> int:
    return len(_bundled_constituents(NSE_INDEX_BY_ID[index_id]))


def _download_index_csv(file_name: str) -> str:
    response = httpx.get(
        NSE_INDEX_CSV_URL.format(file_name=file_name),
        headers=REQUEST_HEADERS,
        timeout=REQUEST_TIMEOUT_SECONDS,
        follow_redirects=True,
    )
    response.raise_for_status()
    if not response.text.lstrip("﻿").startswith("Company Name"):
        raise ValueError("response is not an index CSV")
    return response.text


def _bundled_constituents(index: NseIndex) -> list[UniverseStock]:
    return parse_index_csv((BUNDLED_CSV_DIR / index.file_name).read_text(encoding="utf-8"))
