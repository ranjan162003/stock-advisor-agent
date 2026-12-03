"""Shared test setup: never fetch NSE index lists from the network."""
import pytest

from app.data_sources import nse_index_catalog


@pytest.fixture(autouse=True)
def _no_live_nse_downloads(monkeypatch):
    def offline(file_name: str) -> str:
        raise ConnectionError("tests run offline")

    monkeypatch.setattr(nse_index_catalog, "_download_index_csv", offline)
    nse_index_catalog._live_cache.clear()
