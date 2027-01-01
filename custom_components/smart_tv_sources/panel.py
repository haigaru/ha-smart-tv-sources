"""TV thường: đọc ổ cắm đo điện để biết TV bật hay tắt, bật/tắt bằng hồng ngoại."""

from __future__ import annotations

import asyncio
from base64 import b64decode, b64encode
import binascii
from collections.abc import Callable
import logging
from typing import Any

from homeassistant.const import ATTR_ENTITY_ID, ATTR_UNIT_OF_MEASUREMENT, UnitOfPower
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_component import async_update_entity
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util.unit_conversion import PowerConverter

from .const import (
    CONF_CONFIRM_WAIT,
    CONF_IR_CODE,
    CONF_IR_REMOTE,
    CONF_ON_WATTS,
    CONF_POWER_SENSOR,
)

_LOGGER = logging.getLogger(__name__)

TRIES = 2  # số lần phát tối đa khi công suất không đổi
SETTLE = 3  # giây công suất phải giữ nguyên mới coi là có người bấm điều khiển TV


def normalize_code(text: str) -> str:
    """Nhận mã hồng ngoại Broadlink (base64 hoặc hex), trả về base64."""
    text = "".join(text.split()).removeprefix("b64:")
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        try:
            raw = b64decode(text + "=" * (-len(text) % 4), validate=True)
        except binascii.Error as err:
            raise ValueError(text) from err
    if len(raw) < 6 or raw[0] != 0x26:  # 0x26: mã hồng ngoại
        raise ValueError(text)
    return b64encode(raw).decode()


class Panel:
    """Nút nguồn TV thường là một mã chung cho bật và tắt, nên chỉ phát khi lệch."""

    def __init__(
        self,
        hass: HomeAssistant,
        options: dict[str, Any],
        updated: CALLBACK_TYPE,
        switched: Callable[[bool], None],
    ) -> None:
        """updated: trạng thái đổi. switched: TV được bật/tắt không phải do HA."""
        self._hass = hass
        self._opt = options
        self._updated = updated
        self._switched = switched
        self._last = self.is_on  # lần cuối đọc được, bỏ qua lúc ổ cắm mất kết nối
        self._target = False
        self._expected: bool | None = None  # thay đổi sắp tới là do HA
        self._changed = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._cancel_settle: CALLBACK_TYPE | None = None

    @property
    def is_on(self) -> bool | None:
        """None khi chưa có số đo."""
        state = self._hass.states.get(self._opt[CONF_POWER_SENSOR])
        try:
            watts = PowerConverter.convert(
                float(state.state),
                state.attributes.get(ATTR_UNIT_OF_MEASUREMENT, UnitOfPower.WATT),
                UnitOfPower.WATT,
            )
        except (AttributeError, ValueError, HomeAssistantError):
            return None
        return watts > self._opt[CONF_ON_WATTS]

    @callback
    def start(self) -> CALLBACK_TYPE:
        unsub = async_track_state_change_event(
            self._hass, self._opt[CONF_POWER_SENSOR], self._sensor_changed
        )

        @callback
        def stop() -> None:
            unsub()
            self._stop_settle()
            if self._task:
                self._task.cancel()

        return stop

    @callback
    def _stop_settle(self) -> None:
        if self._cancel_settle:
            self._cancel_settle()
            self._cancel_settle = None

    @callback
    def _sensor_changed(self, _event: Event[EventStateChangedData]) -> None:
        on = self.is_on
        if on is None or on == self._last:
            self._updated()
            return
        self._last = on
        self._changed.set()
        self._stop_settle()
        if self._expected == on:
            self._expected = None
        else:
            self._cancel_settle = async_call_later(self._hass, SETTLE, self._settled)
        self._updated()

    @callback
    def _settled(self, _now) -> None:
        self._cancel_settle = None
        self._switched(self._last)

    @callback
    def request(self, on: bool) -> None:
        """Đưa TV về đúng trạng thái; gọi lại giữa chừng thì theo lần gọi cuối."""
        self._target = on
        if self._task is None or self._task.done():
            self._task = self._hass.async_create_background_task(
                self._drive(), "smart_tv_sources panel"
            )

    async def _drive(self) -> None:
        failed = 0
        while (now := self.is_on) is not None and now != self._target:
            if failed == TRIES:
                _LOGGER.warning(
                    "Đã phát mã %s lần nhưng %s không đổi. Kiểm tra hướng Broadlink "
                    "và ngưỡng công suất",
                    TRIES,
                    self._opt[CONF_POWER_SENSOR],
                )
                break
            self._expected = not now
            self._changed.clear()
            try:
                await self._hass.services.async_call(
                    "remote",
                    "send_command",
                    {
                        ATTR_ENTITY_ID: self._opt[CONF_IR_REMOTE],
                        "command": [f"b64:{self._opt[CONF_IR_CODE]}"],
                    },
                    blocking=True,
                )
            except HomeAssistantError as err:
                _LOGGER.warning("Không phát được mã hồng ngoại: %s", err)
                break
            # Luôn chờ kết quả của lần phát này, kể cả khi vừa có lệnh ngược lại:
            # phát tiếp lúc ổ cắm chưa kịp báo thì TV sẽ bị ngược.
            try:
                async with asyncio.timeout(self._opt[CONF_CONFIRM_WAIT]):
                    await self._changed.wait()
            except TimeoutError:
                await async_update_entity(self._hass, self._opt[CONF_POWER_SENSOR])
                if self.is_on == now:
                    failed += 1
            else:
                failed = 0
        self._expected = None
