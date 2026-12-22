"""Mock NSDK event failures and write confirmation on the Bartók DAC."""

import asyncio
from unittest.mock import AsyncMock, Mock, call

import aiohttp
import pytest

from custom_components.dcsaudio.dcs_client import DCSClient

BUFFER = "dcsworker:/dcs/unitSettings/bufferMode"


@pytest.fixture
def client():
    dac = DCSClient("dac.example")
    dac.read_many = AsyncMock(return_value={BUFFER: False})
    dac._create_queue = AsyncMock(side_effect=["old", "new"])
    return dac


@pytest.mark.parametrize("failure", [400, 503, TimeoutError(), OSError(), {"error": 1}])
async def test_poll_error_replaces_queue(client, failure):
    if isinstance(failure, int):
        failure = aiohttp.ClientResponseError(Mock(), (), status=failure)
    resumed = asyncio.Event()

    async def poll(queue, timeout):
        if queue == "old":
            client.read_many.return_value = {BUFFER: True}
            if isinstance(failure, Exception):
                raise failure
            return failure
        resumed.set()
        await asyncio.Future()

    client._poll_queue = AsyncMock(side_effect=poll)
    await client.start([BUFFER])
    try:
        await asyncio.wait_for(resumed.wait(), 4)
        assert client._poll_queue.await_args_list == [call("old", 30), call("new", 30)]
        assert client._state[BUFFER] is True
    finally:
        await client.stop()


async def test_failed_recreation_does_not_reuse_expired_id(client):
    client._create_queue.side_effect = ["expired", OSError(), "replacement"]
    resumed = asyncio.Event()

    async def poll(queue, timeout):
        if queue == "expired":
            raise aiohttp.ClientResponseError(Mock(), (), status=400)
        resumed.set()
        await asyncio.Future()

    client._poll_queue = AsyncMock(side_effect=poll)
    await client.start([BUFFER])
    try:
        await asyncio.wait_for(resumed.wait(), 6)
        assert client._poll_queue.await_args_list == [
            call("expired", 30), call("replacement", 30)
        ]
    finally:
        await client.stop()


async def test_startup_failure_and_poll_task_supervision(client):
    client._create_queue.side_effect = [TimeoutError(), "first", "second"]
    started = asyncio.Queue()

    async def poll(queue, timeout):
        started.put_nowait((queue, timeout))
        await asyncio.Future()

    client._poll_queue = poll
    await client.start([BUFFER], poll_timeout=8, refresh_interval=0.05)
    try:
        assert await asyncio.wait_for(started.get(), 4) == ("first", 8)
        client._poll_task.cancel()
        assert await asyncio.wait_for(started.get(), 2) == ("second", 8)
    finally:
        await client.stop()
    assert client._poll_task is client._refresh_task is None


async def test_write_confirms_device_state_without_push(client):
    client._poll_queue = AsyncMock(side_effect=TimeoutError)
    client.set_data = AsyncMock(return_value="ok")
    listener = Mock()
    client.subscribe(listener)
    await client.start([BUFFER])
    try:
        listener.reset_mock()
        assert await client.set_buffer_mode(True) == "ok"
        listener.assert_not_called()
        client.read_many.return_value = {BUFFER: True}
        await client.set_buffer_mode(True)
        listener.assert_called_once_with({BUFFER: True})
        client.read_many.return_value = {}
        assert await client.set_buffer_mode(False) == "ok"
        assert client.set_data.await_count == 3
        assert client._state[BUFFER] is True
    finally:
        await client.stop()


@pytest.mark.parametrize("response", [None, "", {"error": "failed"}])
async def test_invalid_queue_id_is_rejected(client, response):
    client._get = AsyncMock(return_value=response)
    with pytest.raises(ValueError):
        await DCSClient._create_queue(client, [BUFFER])


async def test_empty_poll_keeps_queue_and_event_read_failure_replaces_it(client):
    resumed = asyncio.Event()
    responses = iter([[], [{"path": BUFFER}]])

    async def poll(queue, timeout):
        if queue == "old":
            client.read_many.return_value = {BUFFER: {"error": "failed"}}
            return next(responses)
        resumed.set()
        await asyncio.Future()

    client._poll_queue = AsyncMock(side_effect=poll)
    await client.start([BUFFER])
    try:
        await asyncio.wait_for(resumed.wait(), 4)
        assert client._state[BUFFER] is False
        assert client._poll_queue.await_args_list == [
            call("old", 30), call("old", 30), call("new", 30)
        ]
    finally:
        await client.stop()
