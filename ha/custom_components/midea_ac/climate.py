"""Midea AC cloud climate platform.

Wraps the midea.py (美的美居 cloud) bridge: every poll/control runs
`/config/midea/midea.py <action> <room>` with HOME=/config inside the HA
container. Cloud control works from anywhere (no LAN token needed).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import threading
from datetime import timedelta

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

_LOGGER = logging.getLogger(__name__)

PYTHON = "/config/midea-venv/bin/python"
MIDEAPY = "/config/midea/midea.py"
ROOMS = ["南卧", "北卧"]
TIMEOUT = 30

_MODE_HVAC = {
    "auto": HVACMode.AUTO,
    "cool": HVACMode.COOL,
    "dry": HVACMode.DRY,
    "heat": HVACMode.HEAT,
    "fan": HVACMode.FAN_ONLY,
}
_HVAC_MODE = {v: k for k, v in _MODE_HVAC.items()}


_CLI_LOCK = threading.Lock()


def _cli(*args):
    # Serialize every midea.py call: two concurrent Meiju cloud logins from the
    # same account (南卧+北卧 polling at the same instant) fail transiently.
    env = dict(os.environ, HOME="/config")
    with _CLI_LOCK:
        return subprocess.run(
            [PYTHON, MIDEAPY, *args], env=env, capture_output=True, text=True, timeout=TIMEOUT
        )


class MideaACClimate(ClimateEntity):
    """A single Midea AC exposed as a standard climate entity."""

    # Slow poll: each update is a full Meiju cloud login + query. 30s default
    # churns the API; 60s keeps state fresh enough for bemfa/米家 sync.
    SCAN_INTERVAL = timedelta(seconds=60)
    _attr_has_entity_name = False
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 1.0
    _attr_min_temp = 16.0
    _attr_max_temp = 32.0
    _attr_hvac_modes = [
        HVACMode.OFF,
        HVACMode.AUTO,
        HVACMode.COOL,
        HVACMode.DRY,
        HVACMode.HEAT,
        HVACMode.FAN_ONLY,
    ]
    _attr_fan_modes = ["auto", "low", "mid", "high"]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, room: str) -> None:
        self._room = room
        self._attr_name = f"{room}空调"
        self._attr_unique_id = f"midea_ac_{room}"
        self._power = False
        self._mode = HVACMode.OFF
        self._target = 26.0
        self._fan = "auto"
        self._current: float | None = None

    @property
    def current_temperature(self) -> float | None:
        return self._current

    @property
    def target_temperature(self) -> float:
        return self._target

    @property
    def hvac_mode(self) -> HVACMode:
        return self._mode

    @property
    def fan_mode(self) -> str:
        return self._fan

    @property
    def hvac_action(self) -> HVACAction:
        if not self._power:
            return HVACAction.OFF
        if self._mode == HVACMode.COOL:
            return HVACAction.COOLING
        if self._mode == HVACMode.HEAT:
            return HVACAction.HEATING
        if self._mode == HVACMode.DRY:
            return HVACAction.DRYING
        if self._mode == HVACMode.FAN_ONLY:
            return HVACAction.FAN
        return HVACAction.IDLE

    async def async_update(self) -> None:
        r = await asyncio.to_thread(_cli, "status", self._room)
        if r.returncode != 0:
            _LOGGER.warning("[%s] status failed: %s", self._room, (r.stderr or r.stdout).strip())
            return
        out = r.stdout
        self._power = "power=ON" in out
        m = re.search(r"\bmode=(\w+)", out)
        if m:
            self._mode = _MODE_HVAC.get(m.group(1), HVACMode.COOL)
        if not self._power:
            self._mode = HVACMode.OFF
        t = re.search(r"\btemp=([\d.]+)", out)
        if t:
            self._target = float(t.group(1))
        f = re.search(r"\bfan=(\w+)", out)
        if f and f.group(1) in self._attr_fan_modes:
            self._fan = f.group(1)
        i = re.search(r"\bindoor=([\d.]+)", out)
        if i:
            self._current = float(i.group(1))

    async def _set(self, *args) -> None:
        r = await asyncio.to_thread(_cli, *args, self._room)
        if r.returncode != 0:
            raise RuntimeError(
                f"[{self._room}] {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}"
            )

    async def async_set_temperature(self, **kwargs) -> None:
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            return
        await self._set("temp", str(int(temp)))
        await self.async_update()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._set("off")
        else:
            mode = _HVAC_MODE.get(hvac_mode)
            if mode is None:
                return
            # midea.py mode/fan/temp all imply power-on
            await self._set("mode", mode)
        await self.async_update()

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._set("fan", fan_mode)
        await self.async_update()

    async def async_turn_on(self) -> None:
        await self._set("on")
        await self.async_update()

    async def async_turn_off(self) -> None:
        await self._set("off")
        await self.async_update()


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    async_add_entities([MideaACClimate(room) for room in ROOMS])
