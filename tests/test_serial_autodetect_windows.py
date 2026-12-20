"""Serial auto-detect on Windows, where a COM port has a single owner.

The probe (`test_serial_device`) opens the port, reads the radio, then closes it;
the real connection opens it again. The serial transport closes in a background
task, after `MeshCore.disconnect()` has returned, so without waiting the real open
runs while the probe still holds the port and Windows refuses access. These tests
model that: a port that refuses a second open while the first handle lives, and a
transport whose close releases the handle later.
"""

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from serial.serialutil import SerialBase, SerialException

from app.models import RadioTransportSnapshot


def _access_denied(port: str) -> SerialException:
    # pyserial's wording on Windows (serialwin32.py).
    return SerialException(
        f"could not open port '{port}': PermissionError(13, 'Access is denied.', None, 5)"
    )


class _ComPorts:
    """Windows COM ports: one open handle per port at a time."""

    def __init__(self) -> None:
        self.held: set[str] = set()
        self.opens: list[str] = []

    def open(self, port: str) -> "_Handle":
        self.opens.append(port)
        if port in self.held:
            raise _access_denied(port)
        self.held.add(port)
        return _Handle(self, port)


class _Handle(SerialBase):
    """A pyserial port object (the probe looks for `SerialBase.is_open`)."""

    def __init__(self, ports: _ComPorts, name: str) -> None:
        super().__init__()
        self._ports = ports
        self._name = name
        self.is_open = True

    def close(self) -> None:
        self.is_open = False
        self._ports.held.discard(self._name)


class _Transport:
    """Like serial_asyncio_fast.SerialTransport: close() releases the port later."""

    def __init__(self, handle: _Handle, release_delay: float | None) -> None:
        self.serial = handle
        self._release_delay = release_delay
        self._tasks: set[asyncio.Task] = set()

    def close(self) -> None:
        if self._release_delay is None:
            return  # never released (a stuck driver)
        task = asyncio.get_running_loop().create_task(self._release())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _release(self) -> None:
        # flush() then close() run in an executor: a few loop turns at least.
        await asyncio.sleep(self._release_delay or 0)
        self.serial.close()


def _fake_meshcore(ports: _ComPorts, *, release_delay: float | None = 0.05):
    """A MeshCore class whose create_serial opens a fake COM port."""

    async def create_serial(port: str, baudrate: int = 115200, **_kwargs):
        transport = _Transport(ports.open(port), release_delay)

        async def disconnect() -> None:
            transport.close()

        async def handle_disconnect(reason: str = "unknown") -> None:
            return None

        connection_manager = SimpleNamespace(
            connection=SimpleNamespace(transport=transport),
            handle_disconnect=handle_disconnect,
        )
        return SimpleNamespace(
            is_connected=True,
            self_info={"name": "node"},
            connection_manager=connection_manager,
            disconnect=disconnect,
        )

    meshcore = MagicMock()
    meshcore.create_serial = AsyncMock(side_effect=create_serial)
    return meshcore


def _auto_detect(*, system: str = "Windows", devices=("COM4",), port: str = ""):
    snapshot = RadioTransportSnapshot(transport="serial", serial_port=port)
    return (
        patch("app.radio.get_transport", new=AsyncMock(return_value=snapshot)),
        patch("app.radio.platform.system", return_value=system),
        patch("app.radio.detect_serial_devices", return_value=list(devices)),
    )


@pytest.fixture
def fast_retry(monkeypatch):
    monkeypatch.setattr("app.radio._PROBED_PORT_RETRY_SECONDS", 0)


class TestComPortModel:
    def test_second_open_refused_while_first_handle_lives(self):
        ports = _ComPorts()
        handle = ports.open("COM4")
        with pytest.raises(SerialException, match=r"PermissionError\(13"):
            ports.open("COM4")
        handle.close()
        ports.open("COM4")


class TestAutoDetectReleasesThePort:
    @pytest.mark.asyncio
    async def test_probe_returns_only_after_the_port_is_closed(self):
        from app.radio import test_serial_device

        ports = _ComPorts()
        with patch("app.radio.MeshCore", _fake_meshcore(ports)):
            assert await test_serial_device("COM4", 115200) is True

        assert ports.held == set()

    @pytest.mark.asyncio
    async def test_auto_detect_connects_on_windows(self):
        """The owner's case: COM4 found by auto-detect, then opened for real."""
        from app.radio import RadioManager

        ports = _ComPorts()
        transport, system, devices = _auto_detect()
        with transport, system, devices, patch("app.radio.MeshCore", _fake_meshcore(ports)):
            rm = RadioManager()
            await rm.connect()

        assert rm.connection_info == "Serial: COM4"
        assert ports.opens == ["COM4", "COM4"]
        assert ports.held == {"COM4"}

    @pytest.mark.asyncio
    async def test_skips_a_port_without_radio_and_connects_to_the_next(self):
        from app.radio import RadioManager

        ports = _ComPorts()
        meshcore = _fake_meshcore(ports)
        real = meshcore.create_serial.side_effect

        async def create_serial(port: str, **kwargs):
            if port == "COM3":
                raise TimeoutError
            return await real(port, **kwargs)

        meshcore.create_serial.side_effect = create_serial
        transport, system, devices = _auto_detect(devices=("COM3", "COM4"))
        with transport, system, devices, patch("app.radio.MeshCore", meshcore):
            rm = RadioManager()
            await rm.connect()

        assert rm.connection_info == "Serial: COM4"

    @pytest.mark.asyncio
    async def test_gives_up_waiting_for_a_port_that_never_closes(self, monkeypatch, caplog):
        from app.radio import test_serial_device

        monkeypatch.setattr("app.radio._SERIAL_RELEASE_TIMEOUT_SECONDS", 0.05)
        ports = _ComPorts()
        with (
            patch("app.radio.MeshCore", _fake_meshcore(ports, release_delay=None)),
            caplog.at_level(logging.WARNING, logger="app.radio"),
        ):
            assert await test_serial_device("COM4", 115200) is True

        assert "still open after the probe" in caplog.text


class TestAccessDeniedRetry:
    @pytest.mark.asyncio
    async def test_retries_a_port_windows_still_refuses_after_the_probe(self, fast_retry):
        from app.radio import RadioManager

        ports = _ComPorts()
        meshcore = _fake_meshcore(ports)
        real = meshcore.create_serial.side_effect
        refusals = iter([True, True])

        async def create_serial(port: str, **kwargs):
            # The probe passes; Windows then refuses the real open twice more.
            if len(ports.opens) >= 1 and next(refusals, False):
                ports.opens.append(port)
                raise _access_denied(port)
            return await real(port, **kwargs)

        meshcore.create_serial.side_effect = create_serial
        transport, system, devices = _auto_detect()
        with transport, system, devices, patch("app.radio.MeshCore", meshcore):
            rm = RadioManager()
            await rm.connect()

        assert rm.connection_info == "Serial: COM4"
        assert len(ports.opens) == 4

    @pytest.mark.asyncio
    async def test_stops_retrying_after_the_last_attempt(self, fast_retry):
        from app.radio import _PROBED_PORT_OPEN_ATTEMPTS, RadioManager

        ports = _ComPorts()
        ports.held.add("COM4")  # another program holds it
        meshcore = MagicMock()
        meshcore.create_serial = AsyncMock(side_effect=_access_denied("COM4"))
        transport, system, devices = _auto_detect()
        with (
            transport,
            system,
            devices,
            patch("app.radio.find_radio_port", new=AsyncMock(return_value="COM4")),
            patch("app.radio.MeshCore", meshcore),
        ):
            rm = RadioManager()
            with pytest.raises(SerialException):
                await rm.connect()

        assert meshcore.create_serial.await_count == _PROBED_PORT_OPEN_ATTEMPTS

    @pytest.mark.asyncio
    async def test_no_retry_for_an_explicit_port(self, fast_retry):
        from app.radio import RadioManager

        meshcore = MagicMock()
        meshcore.create_serial = AsyncMock(side_effect=_access_denied("COM4"))
        transport, system, devices = _auto_detect(port="COM4")
        with transport, system, devices, patch("app.radio.MeshCore", meshcore):
            rm = RadioManager()
            with pytest.raises(SerialException):
                await rm.connect()

        assert meshcore.create_serial.await_count == 1

    @pytest.mark.asyncio
    async def test_no_retry_off_windows(self, fast_retry):
        """Linux and macOS keep their behaviour: one open, the error as it comes."""
        from app.radio import RadioManager

        meshcore = MagicMock()
        meshcore.create_serial = AsyncMock(side_effect=_access_denied("/dev/ttyACM0"))
        transport, system, devices = _auto_detect(system="Linux")
        with (
            transport,
            system,
            devices,
            patch("app.radio.find_radio_port", new=AsyncMock(return_value="/dev/ttyACM0")),
            patch("app.radio.MeshCore", meshcore),
        ):
            rm = RadioManager()
            with pytest.raises(SerialException):
                await rm.connect()

        assert meshcore.create_serial.await_count == 1
