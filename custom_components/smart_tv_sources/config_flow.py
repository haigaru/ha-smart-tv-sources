"""Form cài đặt."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import entity_registry as er, selector as sel
from homeassistant.helpers.entity_component import DATA_INSTANCES

from .const import (
    CONF_APP_WAIT,
    CONF_APP_WAIT_COLD,
    CONF_APPS,
    CONF_CAST,
    CONF_CHANNELS,
    CONF_CONFIRM_WAIT,
    CONF_IR_CODE,
    CONF_IR_REMOTE,
    CONF_KEEP_BOX,
    CONF_KEEP_INPUTS,
    CONF_ON_WAIT,
    CONF_ON_WATTS,
    CONF_POWER_SENSOR,
    CONF_REMOTE,
    CONF_TUNER_APP,
    CONF_TV,
    DEFAULTS,
    DOMAIN,
)
from .learning import LearnError, learn_code
from .panel import normalize_code
from .sources import is_address, keys, parse

_LOGGER = logging.getLogger(__name__)

ADVANCED = "advanced"
PLAIN = "plain_tv"
LEARN = "learn"
PLAIN_KEYS = (CONF_POWER_SENSOR, CONF_IR_REMOTE, CONF_IR_CODE)
# TV thật là Android box thì app truyền hình ghi bằng tên gói.
ANDROID_TUNER = "ar.tvplayer.tv"
FOUND = {CONF_CHANNELS: "found_channels", CONF_APPS: "found_apps"}

type Found = dict[str, dict[str, str]]  # {channels|apps: {địa chỉ: tên}}


async def _discover(hass: HomeAssistant, tv: str) -> Found:
    """Hỏi TV danh sách kênh và app. TV tắt hoặc không hỗ trợ thì để trống."""
    found: Found = {CONF_CHANNELS: {}, CONF_APPS: {}}
    component = hass.data.get(DATA_INSTANCES, {}).get("media_player")
    entity = component.get_entity(tv) if component else None
    if entity is None:
        return found
    try:
        root = await entity.async_browse_media()
        for folder in root.children or []:
            if folder.media_content_id not in found:
                continue
            listing = await entity.async_browse_media(
                folder.media_content_type, folder.media_content_id
            )
            for item in listing.children or []:
                name = item.title.replace("=", " ").strip()
                if folder.media_content_id == CONF_CHANNELS and not is_address(
                    item.media_content_id
                ):
                    continue
                if name:
                    found[folder.media_content_id][item.media_content_id] = name
    except Exception as err:  # noqa: BLE001 - dò được thì tốt, không thì gõ tay
        _LOGGER.debug("Không lấy được danh sách từ %s: %r", tv, err)
    return found


def _number(low: int, high: int, unit: str) -> sel.NumberSelector:
    return sel.NumberSelector(
        sel.NumberSelectorConfig(
            min=low,
            max=high,
            step=1,
            unit_of_measurement=unit,
            mode=sel.NumberSelectorMode.BOX,
        )
    )


def _device_fields(values: dict[str, Any]) -> dict[Any, Any]:
    tv = vol.Required(CONF_TV, default=values.get(CONF_TV, vol.UNDEFINED))
    remote = vol.Optional(
        CONF_REMOTE, description={"suggested_value": values.get(CONF_REMOTE)}
    )
    cast = vol.Optional(
        CONF_CAST, description={"suggested_value": values.get(CONF_CAST)}
    )
    return {
        tv: sel.EntitySelector(sel.EntitySelectorConfig(domain="media_player")),
        remote: sel.EntitySelector(sel.EntitySelectorConfig(domain="remote")),
        cast: sel.EntitySelector(
            sel.EntitySelectorConfig(domain="media_player", integration="cast")
        ),
        vol.Required(PLAIN): _plain_section(values),
    }


def _plain_section(values: dict[str, Any]) -> section:
    values = {**DEFAULTS, **values}

    def optional(key):
        return vol.Optional(key, description={"suggested_value": values.get(key)})

    return section(
        vol.Schema(
            {
                optional(CONF_POWER_SENSOR): sel.EntitySelector(
                    sel.EntitySelectorConfig(domain="sensor", device_class="power")
                ),
                optional(CONF_IR_REMOTE): sel.EntitySelector(
                    sel.EntitySelectorConfig(domain="remote", integration="broadlink")
                ),
                optional(CONF_IR_CODE): sel.TextSelector(),
                vol.Required(LEARN, default=False): sel.BooleanSelector(),
                vol.Required(
                    CONF_KEEP_BOX, default=values[CONF_KEEP_BOX]
                ): sel.BooleanSelector(),
                vol.Required(CONF_ON_WATTS, default=values[CONF_ON_WATTS]): _number(
                    1, 500, "W"
                ),
                vol.Required(
                    CONF_CONFIRM_WAIT, default=values[CONF_CONFIRM_WAIT]
                ): _number(5, 120, "s"),
            }
        ),
        {"collapsed": not any(values.get(key) for key in PLAIN_KEYS)},
    )


def _read_plain(user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Gộp mục TV thường vào các ô còn lại. Trả về (giá trị, lỗi)."""
    values = dict(user_input)
    values |= values.pop(PLAIN)
    learn = values[LEARN]
    code = (values.pop(CONF_IR_CODE, None) or "").strip()
    if code:
        values[CONF_IR_CODE] = code
        try:
            values[CONF_IR_CODE] = normalize_code(code)
        except ValueError:
            if not learn:
                return values, {"base": "bad_code"}
    if learn:
        return values, {} if values.get(CONF_IR_REMOTE) else {"base": "need_broadlink"}
    if 0 < sum(bool(values.get(key)) for key in PLAIN_KEYS) < len(PLAIN_KEYS):
        return values, {"base": "plain_incomplete"}
    return values, {}


def _source_fields(values: dict[str, Any], found: Found) -> dict[Any, Any]:
    values = {**DEFAULTS, **values}

    def text(key):  # xóa trống được, nên chỉ gợi ý chứ không đặt mặc định
        return vol.Optional(key, description={"suggested_value": values[key]})

    fields: dict[Any, Any] = {}
    for key in (CONF_CHANNELS, CONF_APPS):
        fields[text(key)] = sel.TextSelector(sel.TextSelectorConfig(multiline=True))
        used = values[key]
        choices = [
            sel.SelectOptionDict(value=address, label=name)
            for address, name in found[key].items()
            if address not in used
        ]
        if choices:
            fields[
                vol.Optional(
                    FOUND[key],
                    description={"suggested_value": values.get(FOUND[key], [])},
                )
            ] = sel.SelectSelector(
                sel.SelectSelectorConfig(
                    options=choices,
                    multiple=True,
                    mode=sel.SelectSelectorMode.DROPDOWN,
                )
            )
    fields[vol.Required(CONF_KEEP_INPUTS, default=values[CONF_KEEP_INPUTS])] = (
        sel.BooleanSelector()
    )
    fields[vol.Required(ADVANCED)] = section(
        vol.Schema(
            {
                text(CONF_TUNER_APP): sel.TextSelector(),
                **{
                    vol.Required(key, default=values[key]): _number(0, 60, "s")
                    for key in (CONF_ON_WAIT, CONF_APP_WAIT, CONF_APP_WAIT_COLD)
                },
            }
        ),
        {"collapsed": True},
    )
    return fields


def _tv_error(hass: HomeAssistant, tv: str) -> dict[str, str]:
    entry = er.async_get(hass).async_get(tv)
    if entry and entry.platform == DOMAIN:
        return {CONF_TV: "own_tv"}  # tự trỏ vào mình thì lặp vô tận
    return {}


def _read_sources(
    user_input: dict[str, Any], found: Found
) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    """Trả về (options, lỗi, chi tiết lỗi)."""
    options = dict(user_input)
    options |= options.pop(ADVANCED)
    errors: dict[str, str] = {}
    detail = {"line": ""}
    parsed: dict[str, dict[str, str]] = {CONF_CHANNELS: {}, CONF_APPS: {}}
    merged = {}
    for key in parsed:
        lines = [options.get(key) or ""]
        lines += [
            f"{found[key][address]} = {address}"
            for address in options.get(FOUND[key], [])
        ]
        merged[key] = "\n".join(line for line in lines if line.strip())
        try:
            parsed[key] = parse(merged[key])
        except ValueError as err:
            errors[key] = "bad_line"
            detail["line"] = str(err)
    if not errors:
        if both := parsed[CONF_CHANNELS].keys() & parsed[CONF_APPS].keys():
            errors[CONF_APPS] = "bad_line"
            detail["line"] = sorted(both)[0]
        elif not options.get(CONF_REMOTE) and any(
            not is_address(channel) and keys(channel)
            for channel in parsed[CONF_CHANNELS].values()
        ):
            errors["base"] = "need_remote"
        elif not (
            parsed[CONF_CHANNELS] or parsed[CONF_APPS] or options.get(CONF_POWER_SENSOR)
        ):
            errors["base"] = "empty"
    if not errors:
        options |= merged
        for key in FOUND.values():
            options.pop(key, None)
        options[CONF_TUNER_APP] = (options.get(CONF_TUNER_APP) or "").strip()
    return options, errors, detail


class _LearnMixin:
    """Học mã rồi quay lại form cũ, mã tự điền vào ô."""

    _form: str
    _values: dict[str, Any] | None = None  # những gì đã nhập trước khi học
    _error: str | None = None
    _task: asyncio.Task[str] | None = None

    async def _start_learning(self, values: dict[str, Any]) -> ConfigFlowResult:
        self._values, self._error = values, None
        return await self.async_step_learning()

    async def async_step_learning(self, user_input=None) -> ConfigFlowResult:
        if self._task is None:
            self._task = self.hass.async_create_task(
                learn_code(self.hass, self._values[CONF_IR_REMOTE])
            )
        if not self._task.done():
            return self.async_show_progress(
                step_id="learning",
                progress_action="press_power",
                progress_task=self._task,
            )
        task, self._task = self._task, None
        try:
            self._values[CONF_IR_CODE] = task.result()
        except LearnError as err:
            self._error = err.key
        return self.async_show_progress_done(next_step_id=self._form)

    @callback
    def async_remove(self) -> None:
        """Đóng form giữa chừng."""
        if self._task:
            self._task.cancel()

    def _resume(self) -> tuple[dict[str, Any], dict[str, str]]:
        values, self._values = self._values or {}, None
        error, self._error = self._error, None
        return values, {"base": error} if error else {}


class SmartTVConfigFlow(_LearnMixin, ConfigFlow, domain=DOMAIN):
    _form = "user"
    VERSION = 1

    def __init__(self) -> None:
        self._name = ""
        self._device: dict[str, Any] = {}
        self._found: Found = {CONF_CHANNELS: {}, CONF_APPS: {}}

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        values, errors = self._resume()
        if user_input is not None:
            values, errors = _read_plain(user_input)
            errors |= _tv_error(self.hass, user_input[CONF_TV])
            learn = values.pop(LEARN)
            if not errors and learn:
                return await self._start_learning(values)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_TV])
                self._abort_if_unique_id_configured()
                self._device = values
                self._name = self._device.pop(CONF_NAME)
                self._found = await _discover(self.hass, user_input[CONF_TV])
                return await self.async_step_sources()
        name = vol.Required(CONF_NAME, default=values.get(CONF_NAME, vol.UNDEFINED))
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({name: sel.TextSelector(), **_device_fields(values)}),
            errors=errors,
        )

    async def async_step_sources(self, user_input=None) -> ConfigFlowResult:
        values: dict[str, Any] = {}
        entity = er.async_get(self.hass).async_get(self._device[CONF_TV])
        if entity and entity.platform == "androidtv_remote":
            values[CONF_TUNER_APP] = ANDROID_TUNER
        errors: dict[str, str] = {}
        detail = {"line": ""}
        if user_input is not None:
            values, errors, detail = _read_sources(
                {**self._device, **user_input}, self._found
            )
            if not errors:
                return self.async_create_entry(
                    title=self._name, data={}, options=values
                )
            values = {CONF_CHANNELS: "", CONF_APPS: "", CONF_TUNER_APP: "", **values}
        return self.async_show_form(
            step_id="sources",
            data_schema=vol.Schema(_source_fields(values, self._found)),
            errors=errors,
            description_placeholders=detail,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> SmartTVOptionsFlow:
        return SmartTVOptionsFlow()


class SmartTVOptionsFlow(_LearnMixin, OptionsFlowWithReload):
    _form = "init"
    _found: Found | None = None

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        values, errors = self._resume()
        values = values or dict(self.config_entry.options)
        detail = {"line": ""}
        if self._found is None:
            self._found = await _discover(self.hass, values[CONF_TV])
        if user_input is not None:
            plain, plain_errors = _read_plain(user_input)
            learn = plain.pop(LEARN)
            values, errors, detail = _read_sources(plain, self._found)
            if learn and errors.get("base") == "empty":
                errors = {}
            errors |= plain_errors | _tv_error(self.hass, user_input[CONF_TV])
            if not errors and learn:
                return await self._start_learning({CONF_CHANNELS: "", CONF_APPS: "", **values})
            if not errors:
                return self.async_create_entry(data=values)
            values = {CONF_CHANNELS: "", CONF_APPS: "", CONF_TUNER_APP: "", **values}
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {**_device_fields(values), **_source_fields(values, self._found)}
            ),
            errors=errors,
            description_placeholders=detail,
        )
