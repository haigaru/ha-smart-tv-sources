"""Gửi thứ tự nguồn cho HomeKit.

App Nhà xếp nguồn theo DisplayOrder. HomeKit của Home Assistant không gửi giá trị
này nên danh sách hiện lộn xộn. Ở đây thay lớp TV bằng lớp con có thêm DisplayOrder,
và chỉ thêm cho TV ảo của tích hợp này; các TV khác giữ nguyên như cũ.
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

TELEVISION = "TelevisionMediaPlayer"


def encode_order(count: int) -> str:
    """TLV8: mỗi nguồn một mục loại 1, giữa hai mục là dấu ngăn rỗng loại 0."""
    from pyhap import tlv

    parts: list[bytes] = []
    for identifier in range(count):
        if parts:
            parts += [b"\x00", b""]
        parts += [b"\x01", bytes([identifier])]
    return tlv.encode(*parts, to_base64=True)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Gọi trước khi HomeKit dựng phụ kiện. Lỗi thì chỉ mất thứ tự, TV vẫn chạy."""
    if "homekit" not in hass.config.components:
        return
    try:
        from homeassistant.components.homekit import type_media_players  # noqa: F401
        from homeassistant.components.homekit.accessories import TYPES

        base = TYPES[TELEVISION]
        if getattr(base, "smart_tv_sources", False):
            return

        class OrderedTelevision(base):
            smart_tv_sources = True

            def __init__(self, hass, driver, name, entity_id, *args, **kwargs):
                entry = er.async_get(hass).async_get(entity_id)
                self._ordered = entry is not None and entry.platform == DOMAIN
                super().__init__(hass, driver, name, entity_id, *args, **kwargs)
                if self._ordered and self.sources:
                    self.serv_tv.configure_char(
                        "DisplayOrder", value=encode_order(len(self.sources))
                    )

            def add_preload_service(self, service, chars=None, unique_id=None):
                if self._ordered and service == "Television":
                    chars = [*(chars or []), "DisplayOrder"]
                return super().add_preload_service(service, chars, unique_id)

        OrderedTelevision.__name__ = TELEVISION  # HomeKit ghi tên lớp vào thiết bị
        TYPES[TELEVISION] = OrderedTelevision
    except Exception:  # noqa: BLE001 - phần phụ, không được làm hỏng TV ảo
        _LOGGER.warning("Không gửi được thứ tự nguồn cho HomeKit", exc_info=True)
