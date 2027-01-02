import asyncio
from unittest.mock import patch

import pytest
from homeassistant.components.media_player import (
    BrowseMedia,
    MediaPlayerEntity,
    MediaPlayerEntityFeature as F,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.smart_tv_sources.const import DEFAULTS, DOMAIN
from custom_components.smart_tv_sources.sources import keys, parse

TV, REMOTE, E = "media_player.tv", "remote.tv", "media_player.tv_bep"
TUNER = DEFAULTS["tuner_app"]
FEATURES = int(F.TURN_ON | F.TURN_OFF | F.VOLUME_SET | F.SELECT_SOURCE | F.PLAY_MEDIA)
OPT = {
    **DEFAULTS,
    "tv": TV,
    "remote": REMOTE,
    "channels": "VTV1 = 1\nVTV12 = 12\nHTV = tv:dvbt?trip=1.2&srvName=HTV",
    "apps": "YouTube = com.sony.dtv.yt.Main",
}
_sleep = asyncio.sleep


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations): ...


@pytest.fixture
def waits():
    """Bỏ thời gian chờ thật, ghi lại số giây."""
    done = []
    now = [1000.0]

    async def fake(seconds):
        if seconds:  # HA cũng dùng sleep(0)
            done.append(round(seconds, 3))
            now[0] += seconds
        await _sleep(0)

    base = "custom_components.smart_tv_sources.media_player."
    with patch(base + "asyncio.sleep", fake), patch(base + "monotonic", lambda: now[0]):
        yield done


def tv(hass, state="on", **attrs):
    hass.states.async_set(
        TV,
        state,
        {
            "supported_features": FEATURES,
            "source_list": ["HDMI 1", "HDMI 2"],
            "device_class": "tv",
            **attrs,
        },
    )


async def setup(hass, **options):
    entry = MockConfigEntry(domain=DOMAIN, title="TV bếp", options={**OPT, **options})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def record(hass):
    """Ghi mọi lệnh tới TV thật và remote; turn_on làm TV bật."""
    log = []
    real = hass.services.async_call

    async def call(domain, service, data=None, *args, **kwargs):
        target = (data or {}).get("entity_id")
        if target in (TV, REMOTE):
            detail = data.get("media_content_id") or data.get("source")
            log.append((service, data["command"][0] if "command" in data else detail))
            if service == "turn_on":
                tv(hass)
            return None
        return await real(domain, service, data, *args, **kwargs)

    patcher = patch.object(type(hass.services), "async_call", side_effect=call)
    patcher.start()
    return log, patcher.stop


@pytest.fixture
def log(hass):
    entries, stop = record(hass)
    yield entries
    stop()


async def pick(hass, source, blocking=True):
    await hass.services.async_call(
        "media_player",
        "select_source",
        {"entity_id": E, "source": source},
        blocking=blocking,
    )


def test_parse():
    assert parse("A = tv:x?a=1\n\n B=2 ") == {"A": "tv:x?a=1", "B": "2"}
    for bad in ("A", "= 1", "A =", "A=1\nA=2"):
        with pytest.raises(ValueError):
            parse(bad)
    assert keys("12") == ["Num1", "Num2"]
    assert keys("Num1, Enter") == ["Num1", "Enter"]


async def test_sources_and_state(hass, waits, log):
    tv(hass, source="HDMI 1", volume_level=0.2)
    await setup(hass)
    s = hass.states.get(E)
    assert s.attributes["source_list"] == [
        "VTV1", "VTV12", "HTV", "YouTube", "HDMI 1", "HDMI 2",
    ]  # fmt: skip
    assert s.state == "on"
    assert s.attributes["source"] == "HDMI 1"
    assert s.attributes["volume_level"] == 0.2
    assert s.attributes["device_class"] == "tv"


async def test_channel_when_on(hass, waits, log):
    tv(hass, source="HDMI 1")
    await setup(hass)
    await pick(hass, "VTV12")
    assert log == [("play_media", TUNER), ("send_command", "Num1"), ("send_command", "Num2")]
    assert waits == [5, 0.4]
    assert hass.states.get(E).attributes["source"] == "VTV12"
    tv(hass)  # app truyền hình không báo source: vẫn giữ kênh đã chọn
    await hass.async_block_till_done()
    assert hass.states.get(E).attributes["source"] == "VTV12"
    tv(hass, source="HDMI 2")  # đổi bằng điều khiển
    await hass.async_block_till_done()
    assert hass.states.get(E).attributes["source"] == "HDMI 2"


async def test_channel_when_off(hass, waits, log):
    tv(hass, "off")
    await setup(hass)
    await pick(hass, "VTV1")
    assert log == [("turn_on", None), ("play_media", TUNER), ("send_command", "Num1")]
    assert waits == [2, 3, 10]
    assert hass.states.get(E).attributes["source"] == "VTV1"
    tv(hass, "off")
    await hass.async_block_till_done()
    tv(hass)
    await hass.async_block_till_done()
    assert hass.states.get(E).attributes.get("source") is None


async def test_address_app_and_input(hass, waits, log):
    tv(hass)
    await setup(hass)
    for source in ("HTV", "YouTube", "HDMI 2"):
        await pick(hass, source)
    assert log == [
        ("play_media", "tv:dvbt?trip=1.2&srvName=HTV"),
        ("play_media", "com.sony.dtv.yt.Main"),
        ("select_source", "HDMI 2"),
    ]


async def test_last_choice_wins(hass, waits, log):
    tv(hass)
    await setup(hass)
    await asyncio.gather(pick(hass, "VTV1"), pick(hass, "YouTube"))
    assert ("send_command", "Num1") not in log
    assert hass.states.get(E).attributes["source"] == "YouTube"


async def test_turn_off_cancels(hass, waits, log):
    tv(hass)
    await setup(hass)
    await asyncio.gather(
        pick(hass, "VTV1"),
        hass.services.async_call("media_player", "turn_off", {"entity_id": E}, blocking=True),
    )
    assert log[-1][0] == "turn_off"
    assert hass.states.get(E).attributes.get("source") is None


async def test_failure_clears_source(hass, waits):
    tv(hass)
    await setup(hass)  # không có dịch vụ play_media nào nhận TV thật
    with (
        patch(
            "custom_components.smart_tv_sources.media_player.SmartTV._play",
            side_effect=RuntimeError,
        ),
        pytest.raises(RuntimeError),
    ):
        await pick(hass, "YouTube")
    assert hass.states.get(E).attributes.get("source") is None


async def test_remembers_inputs_after_reload(hass, waits, log):
    tv(hass)
    entry = await setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_set(TV, "off", {"source_list": [], "supported_features": FEATURES})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(E).attributes["source_list"][-2:] == ["HDMI 1", "HDMI 2"]
    hass.states.async_set(TV, "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(E).state == "unavailable"


async def test_hide_inputs(hass, waits, log):
    tv(hass)
    await setup(hass, keep_inputs=False)
    assert "HDMI 1" not in hass.states.get(E).attributes["source_list"]


# --- Google Cast ---

CAST = "media_player.cast"


def cast(hass, app=None):
    attrs = {"app_name": app} if app else {}
    hass.states.async_set(CAST, "playing" if app else "off", attrs)


def source(hass):
    return hass.states.get(E).attributes.get("source")


async def test_cast_shows_app_opened_with_remote(hass, waits, log):
    tv(hass)
    cast(hass)
    await setup(hass, cast=CAST)
    await pick(hass, "VTV1")
    cast(hass, "youtube")  # khớp tên app, không phân biệt hoa thường
    await hass.async_block_till_done()
    assert source(hass) == "YouTube"
    cast(hass, "Spotify")
    await hass.async_block_till_done()
    assert source(hass) == "Spotify"
    cast(hass)
    await hass.async_block_till_done()
    assert source(hass) is None
    log.clear()
    await pick(hass, "VTV1")  # phải mở lại app truyền hình
    assert log == [("play_media", TUNER), ("send_command", "Num1")]
    assert source(hass) == "VTV1"


async def test_cast_closing_keeps_chosen_channel(hass, waits, log):
    tv(hass)
    cast(hass, "YouTube")
    await setup(hass, cast=CAST)
    assert source(hass) == "YouTube"
    task = hass.async_create_task(pick(hass, "VTV1"))
    await _sleep(0)
    cast(hass)
    await task
    await hass.async_block_till_done()
    assert source(hass) == "VTV1"


async def test_waits_for_previous_app_to_close(hass, waits, log):
    """TV bật lên ngay ở YouTube và thoát chậm: phím chỉ bấm sau khi đã thoát 5 giây."""
    tv(hass, "off")
    cast(hass)
    await setup(hass, cast=CAST)
    with patch("custom_components.smart_tv_sources.media_player.LEAVE_POLL", 1):
        cast(hass, "YouTube")
        task = hass.async_create_task(pick(hass, "VTV1"))
        while waits.count(1) < 3:
            await _sleep(0)
        assert ("send_command", "Num1") not in log
        cast(hass)
        await task
    assert log[-1] == ("send_command", "Num1")
    assert waits[:3] == [2, 3, 10]
    assert waits[-1] >= 4


async def test_stuck_cast_does_not_block(hass, waits, log):
    tv(hass)
    cast(hass, "YouTube")
    await setup(hass, cast=CAST)
    await pick(hass, "VTV1")
    assert log[-1] == ("send_command", "Num1")
    assert sum(waits) <= 26
    assert source(hass) == "VTV1"


async def test_cast_ignored_while_tv_off(hass, waits, log):
    tv(hass, "off")
    cast(hass)
    await setup(hass, cast=CAST)
    cast(hass, "YouTube")
    await hass.async_block_till_done()
    assert source(hass) is None
    tv(hass)  # TV báo bật sau Cast
    await hass.async_block_till_done()
    assert source(hass) == "YouTube"


# --- Form ---

ADV = {k: DEFAULTS[k] for k in ("tuner_app", "on_wait", "app_wait", "app_wait_cold")}
NO_PLAIN = {"learn": False, "keep_box_on": False, "on_watts": 10, "confirm_wait": 15}


class FakeTV(MediaPlayerEntity):
    entity_id = TV
    _attr_state = "on"
    _attr_supported_features = F(FEATURES) | F.BROWSE_MEDIA

    async def async_browse_media(self, media_content_type=None, media_content_id=None):
        def node(title, mid, kind, children=None):
            return BrowseMedia(
                title=title, media_class="app", media_content_id=mid,
                media_content_type=kind, can_play=True, can_expand=False, children=children,
            )  # fmt: skip

        if not media_content_id:
            return node("TV", "", "", [node("Apps", "apps", "apps"), node("Ch", "channels", "channels")])
        if media_content_id == "apps":
            return node("Apps", "apps", "apps", [node("Netflix", "com.sony.dtv.nf.Main", "app")])
        return node("Ch", "channels", "channels", [node("ANTV", "tv:dvbt?a=1", "channel")])


async def test_flow_with_discovery(hass, waits):
    assert await async_setup_component(hass, "media_player", {})
    await hass.data["entity_components"]["media_player"].async_add_entities([FakeTV()])
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"name": "TV bếp", "tv": TV, "plain_tv": NO_PLAIN}
    )
    assert flow["step_id"] == "sources"
    assert {"found_apps", "found_channels"} <= {str(k) for k in flow["data_schema"].schema}

    async def submit(**data):
        return await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"keep_inputs": True, "advanced": ADV, **data}
        )

    assert (await submit())["errors"] == {"base": "empty"}
    assert (await submit(channels="VTV1"))["errors"] == {"channels": "bad_line"}
    assert (await submit(channels="VTV1 = 1"))["errors"] == {"base": "need_remote"}
    done = await submit(found_apps=["com.sony.dtv.nf.Main"], found_channels=["tv:dvbt?a=1"])
    assert done["type"] == "create_entry"
    options = done["options"]
    assert options["apps"] == "Netflix = com.sony.dtv.nf.Main"
    assert options["channels"] == "ANTV = tv:dvbt?a=1"
    assert "found_apps" not in options
    await hass.async_block_till_done()
    assert hass.states.get(E).attributes["source_list"][:2] == ["ANTV", "Netflix"]

    # Sửa: mục đã thêm không gợi ý lại, xóa trống được, đổi xong có hiệu lực ngay
    form = await hass.config_entries.options.async_init(done["result"].entry_id)
    assert "found_apps" not in {str(k) for k in form["data_schema"].schema}
    form = await hass.config_entries.options.async_configure(
        form["flow_id"],
        {"tv": TV, "remote": REMOTE, "channels": "VTV1 = 1", "keep_inputs": True, "advanced": ADV, "plain_tv": NO_PLAIN},
    )
    assert form["type"] == "create_entry"
    await hass.async_block_till_done()
    assert hass.states.get(E).attributes["source_list"] == ["VTV1"]


async def test_cannot_pick_itself(hass, waits, log):
    tv(hass)
    await setup(hass)
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"name": "x", "tv": E, "plain_tv": NO_PLAIN}
    )
    assert flow["errors"] == {"tv": "own_tv"}


async def homekit_tv(hass, entity_id):
    """Dựng phụ kiện TV đúng cách HomeKit của HA vẫn làm."""
    from homeassistant.components.homekit.accessories import get_accessory
    from homeassistant.components.homekit.iidmanager import AccessoryIIDStorage
    from pyhap.loader import get_loader
    from unittest.mock import MagicMock

    storage = AccessoryIIDStorage(hass, "test")
    await storage.async_initialize()
    driver = MagicMock(loop=hass.loop, loader=get_loader(), iid_storage=storage)
    return get_accessory(hass, driver, hass.states.get(entity_id), 1, {"name": "TV"})


def display_order(acc):
    return [
        c.get_value() for c in acc.serv_tv.characteristics if c.display_name == "DisplayOrder"
    ]


async def test_homekit_lists_sources_in_order(hass, waits, log):
    """HomeKit phải thấy đủ kênh/app theo đúng thứ tự và chọn được, kể cả khi TV tắt."""
    import base64

    hass.config.components.add("homekit")
    tv(hass, "off")
    await setup(hass)
    acc = await homekit_tv(hass, E)
    assert acc.sources == ["VTV1", "VTV12", "HTV", "YouTube", "HDMI 1", "HDMI 2"]
    order = base64.b64decode(display_order(acc)[0])
    assert order == b"\x00\x00".join(bytes([1, 1, i]) for i in range(1, 7))
    ids = {
        s.get_characteristic("ConfiguredName").value: s.get_characteristic("Identifier").value
        for s in acc.services
        if s.display_name == "InputSource"
    }
    assert ids == {name: i for i, name in enumerate(acc.sources, start=1)}
    assert acc.char_input_source.value == 0
    acc.to_HAP()  # gửi được cho iPhone, không lỗi mã hóa

    acc.set_input_source(1)
    for _ in range(50):
        await _sleep(0)
    await hass.async_block_till_done()
    assert log[-1] == ("send_command", "Num1")
    acc.async_update_state(hass.states.get(E))
    assert acc.char_input_source.value == 1

    # TV khác không bị đụng tới
    assert display_order(await homekit_tv(hass, TV)) == []


async def test_volume(hass, waits, log):
    """Âm lượng chuyển sang TV thật; cờ assumed_state giữ thanh âm lượng khi TV tắt."""
    tv(hass, "off", assumed_state=True)
    await setup(hass)
    s = hass.states.get(E)
    assert s.attributes["assumed_state"] is True
    assert F(s.attributes["supported_features"]) & F.VOLUME_SET
    await hass.services.async_call(
        "media_player", "volume_set", {"entity_id": E, "volume_level": 0.3}, blocking=True
    )
    assert log == [("volume_set", None)]


async def test_tuner_already_open_only_sends_number(hass, waits, log):
    tv(hass)
    await setup(hass, apps=f"YouTube = com.sony.dtv.yt.Main\nTiviMate = {TUNER}")
    await pick(hass, "VTV1")
    log.clear(), waits.clear()
    await pick(hass, "VTV12")
    assert log == [("send_command", "Num1"), ("send_command", "Num2")]
    assert waits == [0.4]

    await pick(hass, "YouTube")  # rời app truyền hình thì phải mở lại
    log.clear()
    await pick(hass, "VTV1")
    assert log == [("play_media", TUNER), ("send_command", "Num1")]

    await pick(hass, "YouTube")
    await pick(hass, "TiviMate")  # mở app từ danh sách cũng được tính
    log.clear(), waits.clear()
    await pick(hass, "VTV1")
    assert log == [("send_command", "Num1")]
    assert waits == [5]

    tv(hass, "off")  # tắt rồi bật lại thì mở lại từ đầu
    await hass.async_block_till_done()
    tv(hass)
    await hass.async_block_till_done()
    log.clear()
    await pick(hass, "VTV1")
    assert log[0] == ("play_media", TUNER)


async def test_quick_channel_change_opens_tuner_once(hass, waits, log):
    tv(hass)
    await setup(hass)
    await asyncio.gather(pick(hass, "VTV1"), pick(hass, "VTV12"))
    assert log.count(("play_media", TUNER)) == 1
    assert log[-2:] == [("send_command", "Num1"), ("send_command", "Num2")]
    assert len(log) == 3
