"""Midea AC cloud climate platform (via midea.py cloud bridge)."""

from __future__ import annotations

import logging

from homeassistant.const import Platform

_LOGGER = logging.getLogger(__name__)

DOMAIN = "midea_ac"
PLATFORMS: list[Platform] = [Platform.CLIMATE]
