"""Gửi thứ tự nguồn cho HomeKit.

App Nhà xếp nguồn theo DisplayOrder. HomeKit của Home Assistant không gửi giá trị
này, lại đánh số nguồn từ 0 trong khi Apple quy định 0 không hợp lệ. Ở đây thay lớp
TV bằng lớp con có DisplayOrder và đánh số từ 1, chỉ áp dụng cho TV ảo của tích hợp
này; các TV khác giữ nguyên như cũ.
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_when_setup

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

TELEVISION = "TelevisionMediaPlayer"
INPUT = "InputSource"


def encode_order(count: int) -> str:
    """TLV8: mỗi nguồn một mục loại 1, giữa hai mục là dấu ngăn rỗng loại 0."""
    from pyhap import tlv

    parts: list[bytes] = []
    for identifier in range(1, count + 1):
        if parts:
            parts += [b"\x00", b""]
        parts += [b"\x01", bytes([identifier])]
    return tlv.encode(*parts, to_base64=True)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Chờ HomeKit nạp xong (nếu có dùng) rồi mới thay lớp TV."""
    async_when_setup(hass, "homekit", _async_patch)


async def _async_patch(hass: HomeAssistant, _component: str) -> None:
    """HomeKit chỉ dựng phụ kiện khi HA đã chạy xong nên thay ở đây là kịp.

    Lỗi thì chỉ mất thứ tự, TV vẫn chạy.
    """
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
                    inputs = [s for s in self.services if s.display_name == INPUT]
                    for identifier, service in enumerate(inputs, start=1):
                        service.configure_char("Identifier", value=identifier)
                    self.serv_tv.configure_char(
                        "DisplayOrder", value=encode_order(len(self.sources))
                    )

            def add_preload_service(self, service, chars=None, unique_id=None):
                if self._ordered and service == "Television":
                    chars = [*(chars or []), "DisplayOrder"]
                return super().add_preload_service(service, chars, unique_id)

            def set_input_source(self, value):
                super().set_input_source(value - 1 if self._ordered else value)

            @callback
            def _async_update_input_state(self, hk_state, new_state):
                if not self._ordered or not self.support_select_source:
                    super()._async_update_input_state(hk_state, new_state)
                    return
                names = self._get_ordered_source_list_from_state(new_state)
                source = new_state.attributes.get(self.source_key)
                current = next(
                    (n for n in names if self._mapped_sources.get(n) == source), None
                )
                self.char_input_source.set_value(
                    self.sources.index(current) + 1 if current in self.sources else 0
                )

        OrderedTelevision.__name__ = TELEVISION  # HomeKit ghi tên lớp vào thiết bị
        TYPES[TELEVISION] = OrderedTelevision
    except Exception:  # noqa: BLE001 - phần phụ, không được làm hỏng TV ảo
        _LOGGER.warning("Không gửi được thứ tự nguồn cho HomeKit", exc_info=True)
