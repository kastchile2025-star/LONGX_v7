"""Cliente de Yahoo Finance con caché local al proyecto."""

from pathlib import Path

import yfinance as yf

yf.set_tz_cache_location(str(Path(__file__).resolve().parent / "datos" / "cache" / "yahoo"))
