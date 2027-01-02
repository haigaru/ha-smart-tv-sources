"""TV ảo, chuyển mọi lệnh tới TV thật và tự lo phần chọn kênh/app."""

from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import Any

from homeassistant.components.media_player import (
    ATTR_INPUT_SOURCE,
    ATTR_INPUT_SOURCE_LIST,
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_VOLUME_LEVEL,
    ATTR_MEDIA_VOLUME_MUTED,
    DOMAIN as MEDIA_PLAYER_DOMAIN,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature as Feature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ASSUMED_STATE,
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_component import async_update_entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .const import (
    CONF_APP_WAIT,
    CONF_APP_WAIT_COLD,
    CONF_APPS,
    CONF_CAST,
    CONF_CHANNELS,
    CONF_KEEP_BOX,
    CONF_KEEP_INPUTS,
    CONF_ON_WAIT,
    CONF_POWER_SENSOR,
    CONF_REMOTE,
    CONF_TUNER_APP,
    CONF_TV,
    DEFAULTS,
    DOMAIN,
)
from .panel import Panel
from .sources import is_address, keys, parse

_LOGGER = logging.getLogger(__name__)

FORWARDED = (
    Feature.TURN_ON
    | Feature.TURN_OFF
    | Feature.VOLUME_SET
    | Feature.VOLUME_STEP
    | Feature.VOLUME_MUTE
    | Feature.PLAY
    | Feature.PAUSE
    | Feature.STOP
    | Feature.NEXT_TRACK
    | Feature.PREVIOUS_TRACK
    | Feature.PLAY_MEDIA
)
# Ghi bằng chữ: HA 2026.12 đã bỏ MediaPlayerState.STANDBY
NOT_ON = ("off", "standby", STATE_UNAVAILABLE, STATE_UNKNOWN)
ON_TIMEOUT = 20  # giây chờ TV báo đã bật
POLL = 2  # giây giữa hai lần hỏi lại trạng thái TV
KEY_GAP = 0.4  # giây giữa hai phím
LEAVE_TIMEOUT = 20  # giây tối đa chờ app cũ đóng
LEAVE_POLL = 0.5


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([SmartTV(entry)])


class _Superseded(Exception):
    """Người dùng đã chọn nguồn khác hoặc tắt TV giữa chừng."""


class _TVMemory(ExtraStoredData):
    def __init__(self, inputs: list[str], features: int, box_on: bool | None) -> None:
        self.data = {"inputs": inputs, "features": features, "box_on": box_on}

    def as_dict(self) -> dict[str, Any]:
        return self.data


class SmartTV(RestoreEntity, MediaPlayerEntity):
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry) -> None:
        self._opt = {**DEFAULTS, **entry.options}
        self._tv: str = self._opt[CONF_TV]
        self._channels = parse(self._opt[CONF_CHANNELS])
        self._apps = parse(self._opt[CONF_APPS])
        self._custom = [*self._channels, *self._apps]
        # Nhiều TV chỉ báo đầu vào sau khi bật. Nhớ lại để danh sách không đổi
        # sau mỗi lần khởi động HA (HomeKit phải dựng lại TV khi danh sách đổi).
        self._inputs: list[str] = []
        self._features = FORWARDED
        self._selected: str | None = None
        # Thời điểm app truyền hình sẵn sàng nhận phím; None là chưa mở. Phần lớn TV
        # không báo đang mở app nào, nên chỉ biết được những gì mở qua TV ảo.
        self._tuner_ready: float | None = None
        self._cast: str | None = self._opt.get(CONF_CAST)
        self._cast_source = False  # nguồn đang hiện là do Cast báo
        self._app_left: float | None = None  # lúc app cũ (theo Cast) vừa đóng
        self._run = 0
        self._busy = False
        # Chỉ có với TV thường: TV thật ở trên khi đó là Android box cắm vào TV.
        self._panel: Panel | None = None
        # Box hay rớt mạng khi ngủ, nên nhớ lần bật/tắt thật cuối cùng.
        self._box_on: bool | None = None
        self._paused = False  # đã tạm dừng box lúc tắt riêng TV
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title
        )

    # --- Trạng thái ---

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if stored := await self.async_get_last_extra_data():
            data = stored.as_dict()
            self._inputs = data["inputs"]
            self._features = Feature(data["features"])
            self._box_on = data.get("box_on")
        self._remember()
        if self._opt.get(CONF_POWER_SENSOR):
            if (on := self._box_state()) is not None:
                self._box_on = on
            self._panel = Panel(
                self.hass, self._opt, self.async_write_ha_state, self._panel_switched
            )
            self.async_on_remove(self._panel.start())
        self.async_on_remove(
            async_track_state_change_event(self.hass, self._tv, self._tv_changed)
        )
        if self._cast:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, self._cast, self._cast_changed
                )
            )
            if not self._is_off() and (app := self._cast_app()):
                self._show_cast_app(app)

    async def async_will_remove_from_hass(self) -> None:
        self._run += 1  # dừng lượt chuyển kênh đang dở

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        return _TVMemory(self._inputs, int(self._features), self._box_on)

    def _remember(self) -> None:
        state = self.hass.states.get(self._tv)
        if state is None or state.state == STATE_UNAVAILABLE:
            return
        self._inputs = list(state.attributes.get(ATTR_INPUT_SOURCE_LIST) or self._inputs)
        self._features = Feature(state.attributes.get(ATTR_SUPPORTED_FEATURES, 0))

    @callback
    def _tv_changed(self, event: Event[EventStateChangedData]) -> None:
        self._remember()
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None or new.state in NOT_ON:
            self._tuner_ready = None
        if not self._busy and new is not None:
            if new.state == MediaPlayerState.OFF:
                self._selected = None
            elif (source := new.attributes.get(ATTR_INPUT_SOURCE)) and (
                old is None or source != old.attributes.get(ATTR_INPUT_SOURCE)
            ):
                self._selected = None  # có người đổi đầu vào bằng điều khiển
                self._tuner_ready = None
            # Cast hay báo app trước khi TV báo đã bật, nên lúc TV bật phải xem lại.
            if new.state not in NOT_ON and (old is None or old.state in NOT_ON):
                if app := self._cast_app():
                    self._show_cast_app(app)
        self._follow_box()
        self.async_write_ha_state()

    # --- TV thường và box bật/tắt theo nhau ---

    def _box_state(self) -> bool | None:
        """None khi box mất kết nối: không biết đang bật hay tắt."""
        state = self.hass.states.get(self._tv)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return state.state not in NOT_ON

    @callback
    def _follow_box(self) -> None:
        on = self._box_state()
        if self._panel is None or on is None or on == self._box_on:
            return
        known = self._box_on is not None
        self._box_on = on
        self._paused = False
        # HA đang khởi động thì chỉ ghi nhận, tránh tự bật TV.
        if known and self.hass.state is CoreState.running:
            self._panel.request(on)

    @callback
    def _panel_switched(self, on: bool) -> None:
        """Có người bật/tắt TV bằng điều khiển của TV."""
        self.hass.async_create_task(self._switch_box(on))

    async def _switch_box(self, on: bool) -> None:
        try:
            if not on and self._opt[CONF_KEEP_BOX]:
                await self._pause_box()
            elif self._box_state() != on:
                await self._call("turn_on" if on else "turn_off")
            elif on:
                await self._resume_box()
        except HomeAssistantError as err:
            _LOGGER.warning("Không điều khiển được %s: %s", self._tv, err)

    async def _pause_box(self) -> None:
        """TV tắt mà box vẫn chạy: dừng video để nó không phát tiếp."""
        if self._box_state():
            self._paused = True
            await self._call("media_pause")

    async def _resume_box(self) -> None:
        if self._paused:
            self._paused = False
            await self._call("media_play")

    @staticmethod
    def _app_of(state: State | None) -> str | None:
        if state is None or state.state in NOT_ON:
            return None
        return state.attributes.get("app_name")

    def _cast_app(self) -> str | None:
        """App mà Cast báo đang mở; chỉ những app có hỗ trợ Cast, như YouTube."""
        return self._app_of(self.hass.states.get(self._cast)) if self._cast else None

    def _show_cast_app(self, app: str) -> None:
        names = {name.casefold(): name for name in self._apps}
        self._selected = names.get(app.casefold(), app)
        self._cast_source = True
        self._tuner_ready = None  # app truyền hình không còn ở trên cùng

    @callback
    def _cast_changed(self, event: Event[EventStateChangedData]) -> None:
        old = self._app_of(event.data["old_state"])
        new = self._app_of(event.data["new_state"])
        if old == new:
            return
        if new is None:
            self._app_left = monotonic()
        if self._busy or self._is_off():
            return
        if new:
            self._show_cast_app(new)
        elif self._cast_source:
            self._selected = None  # đã thoát app, không biết TV đang mở gì
            self._cast_source = False
        self.async_write_ha_state()

    def _attribute(self, name: str) -> Any:
        state = self.hass.states.get(self._tv)
        return state.attributes.get(name) if state else None

    @property
    def available(self) -> bool:
        if self._panel and self._panel.is_on is not None:
            return True
        state = self.hass.states.get(self._tv)
        return state is not None and state.state != STATE_UNAVAILABLE

    @property
    def assumed_state(self) -> bool:
        # Có cờ này thì giao diện HA vẫn hiện âm lượng khi TV báo đang tắt.
        return bool(self._attribute(ATTR_ASSUMED_STATE))

    @property
    def state(self) -> MediaPlayerState | None:
        panel_on = self._panel.is_on if self._panel else None
        if panel_on is False:
            return MediaPlayerState.OFF
        if panel_on and not self._box_state():
            return MediaPlayerState.ON
        state = self.hass.states.get(self._tv)
        try:
            return MediaPlayerState(state.state) if state else None
        except ValueError:
            return None

    @property
    def supported_features(self) -> Feature:
        features = (self._features & FORWARDED) | Feature.SELECT_SOURCE
        if self._panel:
            features |= Feature.TURN_ON | Feature.TURN_OFF
        return features

    @property
    def source_list(self) -> list[str]:
        inputs = self._inputs if self._opt[CONF_KEEP_INPUTS] else []
        return [*self._custom, *(i for i in inputs if i not in self._custom)]

    @property
    def source(self) -> str | None:
        return self._selected or self._attribute(ATTR_INPUT_SOURCE)

    @property
    def volume_level(self) -> float | None:
        return self._attribute(ATTR_MEDIA_VOLUME_LEVEL)

    @property
    def is_volume_muted(self) -> bool | None:
        return self._attribute(ATTR_MEDIA_VOLUME_MUTED)

    @property
    def media_title(self) -> str | None:
        return self._selected or self._attribute("media_title")

    # --- Chọn nguồn ---

    async def async_select_source(self, source: str) -> None:
        self._run += 1
        run = self._run
        self._busy = True
        self._cast_source = False
        self._selected = source if source in self._custom else None
        self.async_write_ha_state()
        try:
            await self._open(source, run)
        except _Superseded:
            return
        except Exception:
            if run == self._run:
                self._selected = None
            raise
        finally:
            if run == self._run:
                self._busy = False
                self.async_write_ha_state()

    async def _open(self, source: str, run: int) -> None:
        cold = await self._ensure_on(run)
        if source in self._channels and not is_address(self._channels[source]):
            await self._open_tuner(cold, run)
            await self._press(keys(self._channels[source]), run)
            return
        self._tuner_ready = None
        if source in self._channels:
            await self._play("channel", self._channels[source])
        elif source in self._apps:
            await self._play("app", self._apps[source])
            if self._apps[source] == self._opt[CONF_TUNER_APP]:
                self._tuner_ready = monotonic() + self._tuner_wait(cold)
        else:
            await self._call("select_source", {ATTR_INPUT_SOURCE: source})

    def _tuner_wait(self, cold: bool) -> float:
        return self._opt[CONF_APP_WAIT_COLD if cold else CONF_APP_WAIT]

    async def _open_tuner(self, cold: bool, run: int) -> None:
        """Mở app truyền hình; đang mở sẵn thì chỉ chờ nốt nếu nó chưa kịp lên."""
        if not (tuner := self._opt[CONF_TUNER_APP]):
            return
        if cold or self._tuner_ready is None:
            self._tuner_ready = None
            await self._play("app", tuner)
            self._tuner_ready = monotonic() + self._tuner_wait(cold)
        if (left := self._tuner_ready - monotonic()) > 0:
            await self._sleep(left, run)
        # App cũ đóng chậm thì app truyền hình lên muộn, bấm phím lúc này sẽ mất.
        deadline = monotonic() + LEAVE_TIMEOUT
        while self._cast_app() and monotonic() < deadline:
            await self._sleep(LEAVE_POLL, run)
        if self._app_left is not None:
            ready = self._app_left + self._opt[CONF_APP_WAIT]
            if (left := ready - monotonic()) > 0:
                await self._sleep(left, run)

    async def _press(self, buttons: list[str], run: int) -> None:
        entity = er.async_get(self.hass).async_get(self._opt[CONF_REMOTE])
        if entity and entity.platform == "androidtv_remote":  # phím số là "1", không "Num1"
            buttons = [key.removeprefix("Num") for key in buttons]
        for index, key in enumerate(buttons):
            if index:
                await self._sleep(KEY_GAP, run)
            await self.hass.services.async_call(
                "remote",
                "send_command",
                {ATTR_ENTITY_ID: self._opt[CONF_REMOTE], "command": [key]},
                blocking=True,
                context=self._context,
            )

    async def _ensure_on(self, run: int) -> bool:
        """Bật TV nếu đang tắt. Trả về True nếu vừa phải bật."""
        if self._panel:
            self._panel.request(True)
            self._paused = False  # sắp mở nguồn khác, không cần phát tiếp
        if not self._is_off():
            return False
        await self._call("turn_on")
        for _ in range(ON_TIMEOUT // POLL):
            await self._sleep(POLL, run)
            if not self._is_off():
                break
            # Có TV lúc tắt chỉ được HA hỏi 2 phút một lần, nên phải hỏi ngay.
            await async_update_entity(self.hass, self._tv)
        await self._sleep(self._opt[CONF_ON_WAIT], run)
        return True

    def _is_off(self) -> bool:
        state = self.hass.states.get(self._tv)
        return state is None or state.state in NOT_ON

    async def _sleep(self, seconds: float, run: int) -> None:
        await asyncio.sleep(seconds)
        if run != self._run:
            raise _Superseded

    # --- Chuyển lệnh sang TV thật ---

    async def _call(self, service: str, data: dict[str, Any] | None = None) -> None:
        await self.hass.services.async_call(
            MEDIA_PLAYER_DOMAIN,
            service,
            {ATTR_ENTITY_ID: self._tv, **(data or {})},
            blocking=True,
            context=self._context,
        )

    async def _play(self, media_type: str, media_id: str) -> None:
        await self._call(
            "play_media",
            {ATTR_MEDIA_CONTENT_TYPE: media_type, ATTR_MEDIA_CONTENT_ID: media_id},
        )

    async def async_turn_on(self) -> None:
        if self._panel:
            self._panel.request(True)
            if self._box_state():
                await self._resume_box()
                return
        await self._call("turn_on")

    async def async_turn_off(self) -> None:
        self._run += 1  # bỏ lượt chuyển kênh đang dở
        self._busy = False
        self._selected = None
        self._tuner_ready = None
        self.async_write_ha_state()
        if self._panel:
            self._panel.request(False)
            # Ổ cắm mất kết nối thì không tắt được TV, đành tắt box.
            if self._opt[CONF_KEEP_BOX] and self._panel.is_on is not None:
                await self._pause_box()
                return
        await self._call("turn_off")

    async def async_set_volume_level(self, volume: float) -> None:
        await self._call("volume_set", {ATTR_MEDIA_VOLUME_LEVEL: volume})

    async def async_volume_up(self) -> None:
        await self._call("volume_up")

    async def async_volume_down(self) -> None:
        await self._call("volume_down")

    async def async_mute_volume(self, mute: bool) -> None:
        await self._call("volume_mute", {ATTR_MEDIA_VOLUME_MUTED: mute})

    async def async_media_play(self) -> None:
        await self._call("media_play")

    async def async_media_pause(self) -> None:
        await self._call("media_pause")

    async def async_media_stop(self) -> None:
        await self._call("media_stop")

    async def async_media_next_track(self) -> None:
        await self._call("media_next_track")

    async def async_media_previous_track(self) -> None:
        await self._call("media_previous_track")

    async def async_play_media(
        self, media_type: str, media_id: str, **kwargs: Any
    ) -> None:
        self._tuner_ready = None
        await self._play(media_type, media_id)
