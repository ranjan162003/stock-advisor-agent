"""Price history and company fundamentals from Yahoo Finance (free, no API key)."""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

# Yahoo copes with ~100 symbols per download; bigger batches (NIFTY 500) go in chunks.
PRICE_DOWNLOAD_CHUNK_SIZE = 100


def fetch_closing_price_history(tickers: list[str], period: str) -> dict[str, pd.Series]:
    """Download adjusted daily closes for all tickers in batched requests.

    Tickers with no data (delisted, typo, wrong suffix) are simply absent from
    the result — callers report them as skipped.
    """
    return {ticker: bars["Close"] for ticker, bars in fetch_daily_bars(tickers, period).items()}


def fetch_daily_bars(
    tickers: list[str], period: str | None = None, start: date | None = None, min_rows: int = 20
) -> dict[str, pd.DataFrame]:
    """Daily High / Low / Close per ticker (adjusted), for a `period` ("1y") or since `start`.

    Tickers with fewer than `min_rows` sessions are left out (too little history
    makes indicators meaningless).
    """
    bars: dict[str, pd.DataFrame] = {}
    for offset in range(0, len(tickers), PRICE_DOWNLOAD_CHUNK_SIZE):
        bars.update(_download_bars(tickers[offset : offset + PRICE_DOWNLOAD_CHUNK_SIZE], period, start, min_rows))
    return bars


def _download_bars(tickers: list[str], period: str | None, start: date | None, min_rows: int) -> dict[str, pd.DataFrame]:
    if not tickers:
        return {}
    frame = yf.download(
        tickers,
        period=None if start else period,
        start=start.isoformat() if start else None,
        interval="1d",
        auto_adjust=True,
        group_by="ticker",
        threads=True,
        progress=False,
    )
    if frame is None or frame.empty:
        return {}

    bars: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        try:
            ticker_frame = frame[ticker] if isinstance(frame.columns, pd.MultiIndex) else frame
            ticker_bars = ticker_frame[["High", "Low", "Close"]].dropna(subset=["Close"])
        except KeyError:
            continue
        if len(ticker_bars) >= min_rows:
            bars[ticker] = ticker_bars
    return bars


def fetch_company_profile(ticker: str) -> dict[str, Any]:
    """Return Yahoo's `info` dict (name, sector, valuation and balance-sheet ratios).

    Yahoo occasionally rate-limits or omits this; an empty dict is a valid
    "no fundamentals available" answer, not an error.
    """
    try:
        return yf.Ticker(ticker).info or {}
    except Exception as exc:  # yfinance raises a wide variety of transport/parse errors
        logger.warning("Fundamentals unavailable for %s: %s", ticker, exc)
        return {}
