"""ASGI entry point: ``uvicorn mock_market.main:app``."""

import logging
import os
from dataclasses import replace

from .app import create_app, static_dir_default
from .config import Settings

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(levelname)s %(name)s: %(message)s")
# httpx logs full request URLs at INFO, and Finnhub's token is a query parameter: keep it out of the logs.
logging.getLogger("httpx").setLevel(logging.WARNING)

_settings = Settings.from_env()
if _settings.static_dir is None:
    _settings = replace(_settings, static_dir=static_dir_default())
app = create_app(_settings)
