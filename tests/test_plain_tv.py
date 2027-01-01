"""TV thường: ổ cắm đo điện + hồng ngoại, box bật/tắt theo nhau."""

import asyncio
from base64 import b64encode
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import CoreState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.smart_tv_sources.const import DEFAULTS, DOMAIN
from custom_components.smart_tv_sources.learning import LearnError
from custom_components.smart_tv_sources.panel import normalize_code

BOX, IR, WATTS, E = "media_player.box", "remote.rm", "sensor.tv_power", "media_player.tv_ngu"
CODE = b64encode(bytes.fromhex("2600040011223344")).decode()
OPT = {
    **DEFAULTS, "tv": BOX, "power_sensor": WATTS, "ir_remote": IR, "ir_code": CODE,
    "confirm_wait": 0.05,
}  # fmt: skip


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations): ...


class Room:
    """Phòng giả: TV đảo trạng thái mỗi khi nhận mã, ổ cắm báo lại công suất."""

    def __init__(self, hass):
        self.hass, self.log = hass, []
        self.tv, self.deaf, self.silent = False, 0, False

    def box(self, state):
        attrs = {} if state == "unavailable" else {"supported_features": 153529}
        self.hass.states.async_set(BOX, state, attrs)

    def report(self):
        self.hass.states.async_set(
            WATTS, "60" if self.tv else "0.5", {"unit_of_measurement": "W"}
        )

    def press(self):
        """Bấm nút nguồn trên điều khiển TV."""
        self.tv = not self.tv
        self.report()

    async def call(self, domain, service, data=None, *args, **kwargs):
        target = (data or {}).get("entity_id")
        if target == IR:
            assert data["command"] == [f"b64:{CODE}"]
            self.log.append("ir")
            if self.deaf:
                self.deaf -= 1
                return None
            self.tv = not self.tv
            if not self.silent:
                self.report()
            return None
        if target == BOX:
            self.log.append(service)
            if service.startswith("media_"):
                return None
            self.box("on" if service == "turn_on" else "off")
            return None
        return await self.real(domain, service, data, *args, **kwargs)

    async def settle(self, seconds=0.0):
        await asyncio.sleep(seconds)
        for _ in range(3):
            await self.hass.async_block_till_done(wait_background_tasks=True)

    async def later(self):
        async_fire_time_changed(self.hass, dt_util.utcnow() + timedelta(seconds=4))
        await self.settle()

    def state(self):
        return self.hass.states.get(E).state


@pytest.fixture
async def room(hass):
    r = Room(hass)
    r.real = hass.services.async_call
    with patch.object(type(hass.services), "async_call", side_effect=r.call):
        yield r


async def setup(room, tv=False, box="off", **options):
    room.tv = tv
    room.report()
    room.box(box)
    entry = MockConfigEntry(domain=DOMAIN, title="TV ngủ", options={**OPT, **options})
    entry.add_to_hass(room.hass)
    assert await room.hass.config_entries.async_setup(entry.entry_id)
    await room.settle()
    return entry


async def service(room, name):
    await room.real("media_player", name, {"entity_id": E}, blocking=True)
    await room.settle()


async def test_box_remote_switches_tv(hass, room):
    await setup(room)
    assert room.state() == "off"
    room.box("on")
    await room.settle()
    assert (room.tv, room.state(), room.log) == (True, "on", ["ir"])
    await room.later()
    assert room.log == ["ir"]  # thay đổi do HA gây ra thì không bật box lần nữa
    room.box("off")
    await room.settle()
    assert (room.tv, room.log) == (False, ["ir", "ir"])


async def test_already_matching_sends_nothing(hass, room):
    """TV đã bật bằng điều khiển TV rồi mới bật box: không được tắt nhầm TV."""
    await setup(room, tv=True, box="off")
    room.box("on")
    await room.settle()
    assert (room.tv, room.log) == (True, [])


async def test_box_dropouts_are_ignored(hass, room):
    """Box đang bật, TV đã tắt riêng, box rớt mạng liên tục: TV vẫn phải tắt."""
    await setup(room, tv=False, box="on")
    for _ in range(3):
        room.box("unavailable")
        await room.settle()
        room.box("on")
        await room.settle()
    assert (room.tv, room.log) == (False, [])
    # Nhưng tắt -> mất kết nối khi ngủ -> bật vẫn phải nhận ra
    for state in ("off", "unavailable", "on"):
        room.box(state)
        await room.settle()
    assert (room.tv, room.log) == (True, ["ir"])


async def test_tv_remote_switches_box(hass, room):
    await setup(room)
    room.press()
    await room.settle()
    assert room.log == []
    await room.later()
    assert room.log == ["turn_on"]
    room.press()
    await room.later()
    assert (room.log, room.tv) == (["turn_on", "turn_off"], False)


async def test_short_power_dip_is_ignored(hass, room):
    await setup(room, tv=True, box="on")
    room.press()
    room.press()
    await room.later()
    assert room.log == []


async def test_missed_ir_is_sent_again(hass, room):
    await setup(room)
    room.deaf = 1
    await service(room, "turn_on")
    await room.settle(0.2)
    assert (room.tv, room.log.count("ir")) == (True, 2)


async def test_gives_up_after_two_tries(hass, room, caplog):
    await setup(room)
    room.deaf = 99
    room.box("on")
    await room.settle(0.3)
    assert room.log == ["ir", "ir"]
    assert "Đã phát mã 2 lần" in caplog.text


async def test_quick_on_off_ends_off(hass, room):
    """Tắt ngay khi ổ cắm chưa kịp báo đã bật: phải chờ rồi phát thêm một lần."""
    await setup(room, confirm_wait=5)
    room.silent = True
    await room.real("media_player", "turn_on", {"entity_id": E}, blocking=True)
    await asyncio.sleep(0.01)
    await room.real("media_player", "turn_off", {"entity_id": E}, blocking=True)
    await asyncio.sleep(0.01)
    assert room.log.count("ir") == 1
    room.silent = False
    room.report()
    await room.settle(0.05)
    assert (room.tv, room.log.count("ir")) == (False, 2)


async def test_no_reading_sends_nothing(hass, room):
    await setup(room)
    hass.states.async_set(WATTS, "unavailable")
    room.box("on")
    await room.settle()
    assert (room.log, room.state()) == ([], "on")


async def test_state_and_availability(hass, room):
    await setup(room, tv=True, box="unavailable")
    assert room.state() == "on"
    room.press()
    await room.settle()
    assert room.state() == "off"
    room.box("on")
    hass.states.async_set(WATTS, "0.06", {"unit_of_measurement": "kW"})
    await room.settle()
    assert room.state() == "on"


async def test_startup_does_not_turn_tv_on(hass, room):
    await setup(room, box="off")
    hass.set_state(CoreState.starting)
    room.box("on")
    await room.settle()
    assert room.log == []


async def test_turn_off_switches_both(hass, room):
    await setup(room, tv=True, box="on")
    await service(room, "turn_off")
    assert (room.tv, sorted(room.log), room.state()) == (False, ["ir", "turn_off"], "off")


async def test_keep_box_running(hass, room):
    """Tắt riêng TV thì box chỉ tạm dừng; điều khiển của box vẫn tắt cả hai."""
    await setup(room, tv=True, box="on", keep_box_on=True)
    room.press()
    await room.later()
    assert (room.log, hass.states.get(BOX).state) == (["media_pause"], "on")
    room.press()
    await room.later()
    assert room.log == ["media_pause", "media_play"]
    room.log.clear()
    await service(room, "turn_off")
    assert (room.tv, sorted(room.log), room.state()) == (False, ["ir", "media_pause"], "off")
    await room.later()
    room.log.clear()
    await service(room, "turn_on")
    assert (room.tv, sorted(room.log)) == (True, ["ir", "media_play"])
    await room.later()
    room.log.clear()
    room.box("off")
    await room.settle()
    assert (room.tv, room.log) == (False, ["ir"])
    await room.later()
    room.box("on")
    await room.settle()
    assert (room.tv, room.log) == (True, ["ir", "ir"])


async def test_keep_box_falls_back_without_reading(hass, room):
    await setup(room, tv=True, box="on", keep_box_on=True)
    hass.states.async_set(WATTS, "unavailable")
    await service(room, "turn_off")
    assert room.log == ["turn_off"]


async def test_android_box_number_keys(hass, room):
    remote = er.async_get(hass).async_get_or_create("remote", "androidtv_remote", "x")
    await setup(
        room, tv=True, box="on", channels="VTV12 = 12", remote=remote.entity_id, tuner_app=""
    )
    sent = []

    async def call(domain, service, data=None, *args, **kwargs):
        if domain == "remote":
            sent.append(data["command"][0])
            return None
        return await room.call(domain, service, data, *args, **kwargs)

    with patch.object(type(hass.services), "async_call", side_effect=call):
        await room.real(
            "media_player", "select_source", {"entity_id": E, "source": "VTV12"}, blocking=True
        )
    assert sent == ["1", "2"]


# --- Form ---

ADV = {k: DEFAULTS[k] for k in ("tuner_app", "on_wait", "app_wait", "app_wait_cold")}


def test_normalize_code():
    assert normalize_code("2600040011223344") == normalize_code(f"b64:{CODE}") == CODE
    for bad in ("xin chào", "abcd", "b2000400aabbccdd"):
        with pytest.raises(ValueError):
            normalize_code(bad)


def plain(**data):
    return {"learn": False, "keep_box_on": False, "on_watts": 10, "confirm_wait": 15, **data}


def suggested(form, key):
    fields = next(v for k, v in form["data_schema"].schema.items() if k == "plain_tv").schema.schema
    return next(k for k in fields if k == key).description["suggested_value"]


async def test_form_learns_code(hass, room):
    room.report()
    room.box("on")
    flows = hass.config_entries.flow
    flow = await flows.async_init(DOMAIN, context={"source": "user"})

    async def submit(manager, flow_id, base, **data):
        return await manager.async_configure(flow_id, {**base, "plain_tv": plain(**data)})

    base = {"name": "TV ngủ", "tv": BOX}
    fid = flow["flow_id"]
    assert (await submit(flows, fid, base, power_sensor=WATTS))["errors"] == {"base": "plain_incomplete"}
    assert (await submit(flows, fid, base, learn=True))["errors"] == {"base": "need_broadlink"}
    bad = {"power_sensor": WATTS, "ir_remote": IR, "ir_code": "sai"}
    assert (await submit(flows, fid, base, **bad))["errors"] == {"base": "bad_code"}

    async def learn(manager, flow_id, base, result):
        gate = asyncio.Event()

        async def fake(_hass, entity_id):
            assert entity_id == IR
            await gate.wait()
            if isinstance(result, Exception):
                raise result
            return result

        with patch("custom_components.smart_tv_sources.config_flow.learn_code", fake):
            form = await submit(
                manager, flow_id, base, power_sensor=WATTS, ir_remote=IR, learn=True
            )
            assert form["type"] == "progress"
            gate.set()
            await hass.async_block_till_done()
            return await manager.async_configure(flow_id)

    form = await learn(flows, fid, base, LearnError("no_signal"))
    assert form["errors"] == {"base": "no_signal"}
    assert suggested(form, "power_sensor") == WATTS
    form = await learn(flows, fid, base, CODE)
    assert (form["step_id"], form["errors"]) == ("user", {})
    assert suggested(form, "ir_code") == CODE

    good = {"power_sensor": WATTS, "ir_remote": IR, "ir_code": CODE}
    form = await submit(flows, fid, base, **good)
    assert form["step_id"] == "sources"
    # TV thường không bắt buộc phải có kênh hay app
    done = await flows.async_configure(fid, {"keep_inputs": True, "advanced": ADV})
    assert done["type"] == "create_entry"
    assert done["options"]["ir_code"] == CODE
    assert not {"learn", "plain_tv"} & set(done["options"])
    await hass.async_block_till_done()

    options = hass.config_entries.options
    form = await options.async_init(done["result"].entry_id)
    assert suggested(form, "power_sensor") == WATTS
    base = {"tv": BOX, "channels": "HTV = tv:1", "keep_inputs": True, "advanced": ADV}
    form = await learn(options, form["flow_id"], base, CODE)
    assert form["step_id"] == "init"
    keys = {str(k): k for k in form["data_schema"].schema}
    assert keys["channels"].description["suggested_value"] == "HTV = tv:1"
    # Bỏ trống cả ba mục là thôi dùng TV thường
    done = await submit(options, form["flow_id"], base)
    assert done["type"] == "create_entry"
    assert not {"power_sensor", "ir_remote", "ir_code"} & set(done["data"])


async def test_android_box_tuner_default(hass, room):
    box = er.async_get(hass).async_get_or_create(
        "media_player", "androidtv_remote", "x", suggested_object_id="mibox"
    )
    flows = hass.config_entries.flow
    flow = await flows.async_init(DOMAIN, context={"source": "user"})
    form = await flows.async_configure(
        flow["flow_id"], {"name": "x", "tv": box.entity_id, "plain_tv": plain()}
    )
    advanced = next(v for k, v in form["data_schema"].schema.items() if k == "advanced")
    key = next(k for k in advanced.schema.schema if k == "tuner_app")
    assert key.description["suggested_value"] == "ar.tvplayer.tv"


async def test_learn_code(hass, monkeypatch):
    """Cục Broadlink giả: chưa có gì, rồi nhận được mã; luôn thoát chế độ học."""
    import sys
    from types import ModuleType, SimpleNamespace

    from custom_components.smart_tv_sources import learning

    errors = ModuleType("broadlink_async.exceptions")
    errors.BroadlinkException = type("BroadlinkException", (Exception,), {})
    for name in ("NetworkTimeoutError", "ReadError", "StorageError"):
        setattr(errors, name, type(name, (errors.BroadlinkException,), {}))
    monkeypatch.setitem(sys.modules, "broadlink_async", ModuleType("broadlink_async"))
    monkeypatch.setitem(sys.modules, "broadlink_async.exceptions", errors)
    monkeypatch.setattr(learning, "POLL", 0)
    replies, calls = [errors.ReadError(), bytes.fromhex("2600040011223344")], []

    def check_data():
        reply = replies.pop(0) if replies else errors.ReadError()
        if isinstance(reply, Exception):
            raise reply
        return reply

    api = SimpleNamespace(
        enter_learning=lambda: calls.append("enter"),
        cancel_learning=lambda: calls.append("cancel"),
        check_data=check_data,
    )

    async def request(function, *args):
        return function(*args)

    rm = MockConfigEntry(domain="broadlink")
    rm.add_to_hass(hass)
    entity = er.async_get(hass).async_get_or_create("remote", "broadlink", "x", config_entry=rm)
    hass.data["broadlink"] = SimpleNamespace(
        devices={rm.entry_id: SimpleNamespace(api=api, async_request=request)}
    )
    assert await learning.learn_code(hass, entity.entity_id) == CODE
    assert calls == ["enter", "cancel"]
    monkeypatch.setattr(learning, "TIMEOUT", 0.05)
    with pytest.raises(LearnError, match="no_signal"):
        await learning.learn_code(hass, entity.entity_id)
    with pytest.raises(LearnError, match="learn_failed"):
        await learning.learn_code(hass, "remote.khac")
