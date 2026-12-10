"""Skupna nastavitev logerjev - vedno na stderr, nikoli na stdout.

MCP stdio transport uporablja stdout za sam protokol, zato noben log
(niti naš, niti od httpx ali drugih knjižnic) ne sme pristati tam.
"""

from __future__ import annotations

import logging
import sys


def pridobi_logger(ime: str) -> logging.Logger:
    """Vrne logger z imenom `ime`, ki piše na stderr (brez podvajanja handlerjev)."""
    logger = logging.getLogger(ime)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger
