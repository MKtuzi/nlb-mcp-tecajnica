"""Skupne nastavitve za testni nabor."""

import pytest

from tecajnica import ecb_client


@pytest.fixture(autouse=True)
def _ocisti_predpomnilnik_in_pohitri_retry(monkeypatch):
    """Vsak test dobi prazen predpomnilnik in brez čakanja med poskusi retry."""
    ecb_client._cache.clear()
    monkeypatch.setattr(ecb_client, "ZACETNI_ZAMIK_S", 0.0)
    yield
    ecb_client._cache.clear()
