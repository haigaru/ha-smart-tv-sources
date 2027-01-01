"""Học mã hồng ngoại ngay trong form, chỉ cần bấm một lần."""

from __future__ import annotations

import asyncio
from base64 import b64encode
from contextlib import suppress

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

TIMEOUT = 30
REARM = 12  # cục Broadlink tự thoát chế độ học mà không báo
POLL = 0.5


class LearnError(HomeAssistantError):
    """key là mã lỗi hiện trên form."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


async def learn_code(hass: HomeAssistant, entity_id: str) -> str:
    """Chờ một lần bấm và trả về mã base64."""
    entity = er.async_get(hass).async_get(entity_id)
    data = hass.data.get("broadlink")
    device = getattr(data, "devices", {}).get(entity.config_entry_id if entity else None)
    if device is None:
        raise LearnError("learn_failed")

    from broadlink_async.exceptions import (  # noqa: PLC0415  có sẵn khi đã cài Broadlink
        BroadlinkException,
        NetworkTimeoutError,
        ReadError,
        StorageError,
    )

    api = device.api
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TIMEOUT
    armed_at: float | None = None
    try:
        while loop.time() < deadline:
            if armed_at is None or loop.time() - armed_at >= REARM:
                await device.async_request(api.enter_learning)
                armed_at = loop.time()
            await asyncio.sleep(POLL)
            try:
                code = await device.async_request(api.check_data)
            except (ReadError, StorageError):
                continue  # chưa có gì
            except NetworkTimeoutError:
                armed_at = None
                continue
            if code:
                return b64encode(code).decode()
            armed_at = None
        raise LearnError("no_signal")
    except (BroadlinkException, OSError) as err:
        raise LearnError("learn_failed") from err
    finally:
        if cancel := getattr(api, "cancel_learning", None):
            with suppress(BroadlinkException, OSError):
                await device.async_request(cancel)
