"""Exercise the DAC controls and model sensor through Home Assistant."""

import json
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.const import STATE_OFF, STATE_UNKNOWN
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.dcsaudio.const import DOMAIN
from custom_components.dcsaudio.dcs_client import DCSClient

MAPPER = "dcsworker:/dcs/dacMapper"
MAPPER_V3 = "dcsworker:/dcs/dacMapperV3"
PEAK_CONTROL = "dcsworker:/dcs/controls/audioClamp"
UPSAMPLING = "dcsworker:/dcs/unitSettings/upsamplingMode"
FIRMWARE = "dcsworker:/information/version/controlBoardVersion"
UNIT_TYPE = "dcsworker:/dcs/unitType"
SOFTWARE = "settings:/version"
SERIAL = "test-dac"


@pytest.fixture
def dac(monkeypatch):
    values = {
        UNIT_TYPE: "Bartok DAC",
        FIRMWARE: "3.00",
        SOFTWARE: "0.64.533.0",
        "settings:/deviceName": "Test DAC",
        "dcsworker:/information/unitStatus/serialNumber": SERIAL,
        "network:state/current_mac": "02:00:00:00:00:01",
        MAPPER: 1,
        MAPPER_V3: 4,
        UPSAMPLING: "DSDx4",
        PEAK_CONTROL: False,
        "dcsworker:/dcs/unitSettings/powerSleep": False,
        "player:volume": 30,
        "player:attenuation": -30.0,
        "settings:/mediaPlayer/mute": False,
        "dcsworker:/dcs/inputSampleRateCurrent": 44100,
        "dcsworker:/dcs/currentBitDepth": 16,
        "dcsworker:/information/unitStatus/temperature": 42.0,
        "dcsworker:/dcs/unitSettings/displayBrightness": 5,
        "dcsworker:/dcs/controls/balance": 0.0,
    }
    enums = {
        "settings:/dcs/controls/dacMapperModes": [(n, f"Map{n}") for n in range(1, 4)],
        "settings:/dcs/controls/dacMapperModesV3": [(n, f"Map{n}") for n in range(1, 6)],
        "settings:/dcs/unitSettings/upsamplingStatesVivaldiOne": [
            (mode, mode) for mode in ("DXD", "DSD", "DSDx2")
        ],
        "settings:/dcs/unitSettings/upsamplingStatesV3": [
            (mode, mode) for mode in ("DXD", "DSD", "DSDx2", "DSDx4")
        ],
    }

    async def request(self, endpoint, params, timeout=30):
        path = params["path"]
        if endpoint == "/api/getData":
            if path not in values:
                return {"error": {"name": "CMAbstractWorker::invalidPath"}}
            return [DCSClient.typed_value(values[path])]
        if endpoint == "/api/getRows":
            if path in enums:
                return {
                    "rows": [
                        [f"{path}/{value}", "value", DCSClient.typed_value(value), title]
                        for value, title in enums[path]
                    ]
                }
            return {
                "rows": [
                    [key, "value", DCSClient.typed_value(value), key]
                    for key, value in values.items()
                    if key.rpartition("/")[0] == path
                ]
            }
        if endpoint == "/api/setData":
            writes.append((path, json.loads(params["value"])))
            return {}
        pytest.fail(f"Unexpected NSDK request {endpoint}: {params}")

    writes = []
    start = AsyncMock()
    monkeypatch.setattr(DCSClient, "_get", request)
    monkeypatch.setattr(DCSClient, "start", start)
    return values, enums, writes, start


async def setup_dac(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Test DAC", data={"host": "dac.example"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


def entity_id(hass, platform, key):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{SERIAL}_{key}")


async def test_v3_audio_controls(hass, dac):
    _, _, writes, start = dac
    coordinator = await setup_dac(hass)
    mapper = entity_id(hass, "select", "dac_mapper")
    upsampling = entity_id(hass, "select", "upsampling")
    peak_control = entity_id(hass, "switch", "pcm_peak_control")

    assert hass.states.get(mapper).state == "Map4"
    assert hass.states.get(mapper).attributes["options"] == [f"Map{n}" for n in range(1, 6)]
    assert hass.states.get(upsampling).state == "DSDx4"
    assert "DSDx4" in hass.states.get(upsampling).attributes["options"]
    assert hass.states.get(peak_control).state == STATE_OFF
    subscribed_paths = start.await_args.args[0]
    assert MAPPER_V3 in subscribed_paths
    assert MAPPER not in subscribed_paths
    assert PEAK_CONTROL in subscribed_paths

    await hass.services.async_call(
        "select", "select_option", {"entity_id": mapper, "option": "Map5"}, blocking=True
    )
    await hass.services.async_call(
        "select", "select_option", {"entity_id": upsampling, "option": "DSDx4"}, blocking=True
    )
    await hass.services.async_call("switch", "turn_on", {"entity_id": peak_control}, blocking=True)
    assert writes == [
        (MAPPER_V3, {"type": "i32_", "i32_": 5}),
        (UPSAMPLING, {"type": "string_", "string_": "DSDx4"}),
        (PEAK_CONTROL, {"type": "bool_", "bool_": True}),
    ]

    coordinator.client._notify({MAPPER_V3: 5, PEAK_CONTROL: True})
    assert hass.states.get(mapper).state == "Map5"
    assert hass.states.get(peak_control).state == "on"


@pytest.mark.parametrize(
    ("model", "firmware", "missing_v3_enums"),
    [
        ("Bartok DAC", "2.00", False),
        ("Rossini DAC", None, False),
        ("Vivaldi One", "3.00", False),
        ("Bartok DAC", "3.00", True),
    ],
)
async def test_legacy_audio_fallback(hass, dac, model, firmware, missing_v3_enums):
    values, enums, writes, start = dac
    values[UNIT_TYPE] = model
    if firmware is None:
        del values[FIRMWARE]
    else:
        values[FIRMWARE] = firmware
    values[UPSAMPLING] = "DSDx2"
    if missing_v3_enums:
        del values[PEAK_CONTROL]
        del enums["settings:/dcs/controls/dacMapperModesV3"]
        del enums["settings:/dcs/unitSettings/upsamplingStatesV3"]
    await setup_dac(hass)

    mapper = entity_id(hass, "select", "dac_mapper")
    upsampling = entity_id(hass, "select", "upsampling")
    assert hass.states.get(mapper).attributes["options"] == ["Map1", "Map2", "Map3"]
    assert hass.states.get(upsampling).attributes["options"] == ["DXD", "DSD", "DSDx2"]
    assert entity_id(hass, "switch", "pcm_peak_control") is None
    subscribed_paths = start.await_args.args[0]
    assert MAPPER in subscribed_paths
    assert MAPPER_V3 not in subscribed_paths
    assert PEAK_CONTROL not in subscribed_paths

    await hass.services.async_call(
        "select", "select_option", {"entity_id": mapper, "option": "Map3"}, blocking=True
    )
    assert writes == [(MAPPER, {"type": "i32_", "i32_": 3})]


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        ((), "Bartok DAC · Software 0.64.533.0 · Control board 3.00"),
        ((SOFTWARE,), "Bartok DAC · Control board 3.00"),
        ((UNIT_TYPE, SOFTWARE, FIRMWARE), STATE_UNKNOWN),
    ],
)
async def test_model_sensor(hass, dac, missing, expected):
    values, _, _, _ = dac
    for path in missing:
        del values[path]
    await setup_dac(hass)
    model = entity_id(hass, "sensor", "model")
    assert hass.states.get(model).state == expected


async def test_play_favorite_radio_by_name(hass, dac, monkeypatch):
    _, _, writes, _ = dac
    menu_path = "dcsUiMenu:/ui/radio"
    favorites_path = "airable:http://catalog.example/airable/radios/favorites"
    station_path = "airable:http://catalog.example/id/airable/radio/1"
    metadata = {"metaData": {"serviceID": "airableRadios", "contentPrePlayPath": "airable:preplay"}}
    original_request = DCSClient._get

    async def request(self, endpoint, params, timeout=30):
        if endpoint == "/api/getRows":
            rows = {
                menu_path: [[favorites_path, "container"]],
                favorites_path: [[station_path, "container", "Example FM"]],
                station_path: [[station_path, "Example FM", None, None, "audio", metadata, None, None]],
            }
            if params["path"] in rows:
                return {"rows": rows[params["path"]], "rowsCount": 1}
        return await original_request(self, endpoint, params, timeout)

    monkeypatch.setattr(DCSClient, "_get", request)
    coordinator = await setup_dac(hass)
    player = entity_id(hass, "media_player", "media_player")
    assert hass.states.get(player).attributes["favorite_radios"] == ["Example FM"]

    await hass.services.async_call(
        "media_player",
        "play_media",
        {"entity_id": player, "media_content_id": "Example FM", "media_content_type": "music"},
        blocking=True,
    )
    [(target, payload)] = writes
    assert target == "/player/control"
    assert payload["control"] == "play"
    assert payload["mediaRoles"]["path"] == station_path
    assert payload["mediaRoles"]["mediaData"] == metadata

    coordinator.client._notify({"/player/data": {"state": "playing"}})
    assert hass.states.get(player).attributes["last_radio"] == "Example FM"


@pytest.mark.parametrize(
    ("source", "active", "direction", "expected"),
    [
        ("airableRadios", "second", "next", "first"),
        ("airableRadios", "first", "previous", "second"),
        ("airableRadios", "other", "next", "first"),
        ("airableRadios", "other", "previous", "second"),
        ("Custom Radio", "second", "next", "first"),
        ("Custom Radio", "first", "previous", "second"),
        ("Custom Radio", "other", "next", None),
        ("airableRadios", "only", "next", None),
        ("Tidal", "first", "next", "native"),
    ],
)
async def test_radio_navigation(hass, dac, monkeypatch, source, active, direction, expected):
    values, _, _, _ = dac
    custom = [
        {"name": "First", "url": "http://radio.example/first"},
        {"name": "Second", "url": "http://radio.example/second"},
    ]
    values["settings:/customRadio/radioList"] = {"radioList": custom}
    favorites = [
        {"name": station["name"], "path": f"airable:station/{station['name'].lower()}"}
        for station in custom
    ]
    if active == "only":
        favorites = favorites[:1]
        active = "first"

    monkeypatch.setattr(DCSClient, "get_favorite_radios", AsyncMock(return_value=favorites))
    play_favorite = AsyncMock(return_value=True)
    play_uri = AsyncMock()
    player_next = AsyncMock()
    monkeypatch.setattr(DCSClient, "play_favorite_radio", play_favorite)
    monkeypatch.setattr(DCSClient, "play_uri", play_uri)
    monkeypatch.setattr(DCSClient, "player_next", player_next)
    coordinator = await setup_dac(hass)
    player = entity_id(hass, "media_player", "media_player")
    coordinator.client._notify({
        "/player/data": {
            "state": "playing",
            "controls": {"next_": True} if source == "Tidal" else {},
            "trackRoles": {"mediaData": {"metaData": {"serviceID": source}}},
            "mediaRoles": {
                "path": f"airable:station/{active}" if source == "airableRadios" else "",
                "title": active.capitalize(),
                "mediaData": {"resources": [{"uri": f"http://radio.example/{active}"}]},
            },
        },
    })
    feature = (
        MediaPlayerEntityFeature.NEXT_TRACK
        if direction == "next"
        else MediaPlayerEntityFeature.PREVIOUS_TRACK
    )
    assert bool(hass.states.get(player).attributes["supported_features"] & feature) is (
        expected is not None
    )
    if expected is not None:
        await hass.services.async_call(
            "media_player", f"media_{direction}_track", {"entity_id": player}, blocking=True
        )
    if expected == "native":
        player_next.assert_awaited_once()
    else:
        player_next.assert_not_awaited()
    if expected is not None and source == "airableRadios":
        play_favorite.assert_awaited_once_with(f"airable:station/{expected}")
    else:
        play_favorite.assert_not_awaited()
    if expected is not None and source == "Custom Radio":
        play_uri.assert_awaited_once_with(f"http://radio.example/{expected}", expected.capitalize())
    else:
        play_uri.assert_not_awaited()


async def test_resume_radio_keeps_source_when_names_match(hass, dac, monkeypatch):
    values, _, _, _ = dac
    url = "http://radio.example/custom"
    favorite = {"name": "Same Name", "path": "airable:station/other"}
    values["settings:/customRadio/radioList"] = {"radioList": [{"name": "Same Name", "url": url}]}
    monkeypatch.setattr(DCSClient, "get_favorite_radios", AsyncMock(return_value=[favorite]))
    play_uri = AsyncMock()
    play_favorite = AsyncMock(return_value=True)
    monkeypatch.setattr(DCSClient, "play_uri", play_uri)
    monkeypatch.setattr(DCSClient, "play_favorite_radio", play_favorite)
    coordinator = await setup_dac(hass)
    player = entity_id(hass, "media_player", "media_player")
    coordinator.client._notify({
        "/player/data": {
            "state": "playing",
            "trackRoles": {"mediaData": {"metaData": {"serviceID": "Custom Radio"}}},
            "mediaRoles": {"title": "Same Name", "mediaData": {"resources": [{"uri": url}]}},
        },
    })
    coordinator.client._notify({"/player/data": {"state": "stopped"}})
    action = {
        "entity_id": player,
        "media_content_type": "music",
        "media_content_id": "dcsaudio:resume-radio",
    }
    await hass.services.async_call("media_player", "play_media", action, blocking=True)
    play_uri.assert_awaited_once_with(url, "Same Name")
    play_favorite.assert_not_awaited()

    values["settings:/customRadio/radioList"] = {"radioList": []}
    await hass.services.async_call("media_player", "play_media", action, blocking=True)
    play_favorite.assert_awaited_once_with(favorite["path"])
