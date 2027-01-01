"""Form cài đặt."""

from __future__ import annotations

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
    CONF_KEEP_INPUTS,
    CONF_ON_WAIT,
    CONF_REMOTE,
    CONF_TUNER_APP,
    CONF_TV,
    DEFAULTS,
    DOMAIN,
)
from .sources import is_address, keys, parse

_LOGGER = logging.getLogger(__name__)

ADVANCED = "advanced"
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


def _seconds() -> sel.NumberSelector:
    return sel.NumberSelector(
        sel.NumberSelectorConfig(
            min=0,
            max=60,
            step=1,
            unit_of_measurement="s",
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
    }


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
                    vol.Required(key, default=values[key]): _seconds()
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
        elif not parsed[CONF_CHANNELS] and not parsed[CONF_APPS]:
            errors["base"] = "empty"
    if not errors:
        options |= merged
        for key in FOUND.values():
            options.pop(key, None)
        options[CONF_TUNER_APP] = (options.get(CONF_TUNER_APP) or "").strip()
    return options, errors, detail


class SmartTVConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._name = ""
        self._device: dict[str, Any] = {}
        self._found: Found = {CONF_CHANNELS: {}, CONF_APPS: {}}

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        values = user_input or {}
        if user_input is not None:
            errors = _tv_error(self.hass, user_input[CONF_TV])
            if not errors:
                await self.async_set_unique_id(user_input[CONF_TV])
                self._abort_if_unique_id_configured()
                self._device = dict(user_input)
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


class SmartTVOptionsFlow(OptionsFlowWithReload):
    _found: Found | None = None

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        values = dict(self.config_entry.options)
        errors: dict[str, str] = {}
        detail = {"line": ""}
        if self._found is None:
            self._found = await _discover(self.hass, values[CONF_TV])
        if user_input is not None:
            values, errors, detail = _read_sources(user_input, self._found)
            errors |= _tv_error(self.hass, user_input[CONF_TV])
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
