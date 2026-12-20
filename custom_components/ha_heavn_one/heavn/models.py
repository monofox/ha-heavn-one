from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import time
import uuid

from typing import Any, Callable, TypeVar, cast

from bleak import BleakClient, BleakError
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak_retry_connector import clear_cache, establish_connection

from .handler import HeavnOneData, HeavnOneProtocolHandler

_LOGGER = logging.getLogger(__name__)

WrapFuncType = TypeVar("WrapFuncType", bound=Callable[..., Any])


class BleakCharacteristicMissing(BleakError):
    """Raised when a characteristic is missing from a service."""


class BleakServiceMissing(BleakError):
    """Raised when a service is missing."""


class BleakInvalidDevice(BleakError):
    """Raised when the found device is probably not an HeavnOne."""


UART_WRITE_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
UART_READ_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

RESPONSE_TIMEOUT = 10.0
RESPONSE_IDLE_TIMEOUT = 1.0
DEVICE_INFO_TIMEOUT = 20.0
METRICS_INTERVAL = 10.0

# Maps the (canonical) command of a HeavnOneData response to a key in
# HeavnOneDevice.sensors. Metrics responses are normalized to their GET_*
# command by the protocol handler.
CMD_TO_SENSOR_KEY = {
    HeavnOneProtocolHandler.GET_CO2: "co2",
    HeavnOneProtocolHandler.GET_CO2_ACCURACY: "co2_accuracy",
    HeavnOneProtocolHandler.GET_HUMIDITY: "humidity",
    HeavnOneProtocolHandler.GET_PRESSURE: "pressure",
    HeavnOneProtocolHandler.GET_TEMPERATURE: "temperature",
    HeavnOneProtocolHandler.GET_LIGHT_SENSOR: "illuminance",
}


@dataclasses.dataclass
class HeavnOneDevice:
    """A HEAVN One device holding a persistent BLE connection.

    Note: the dataclass-generated __init__ is skipped because a custom
    __init__ is defined, so every runtime attribute must be set there —
    dataclass field defaults (like ``sensors``' default_factory) are never
    applied otherwise.
    """

    hw_version: str = ""
    sw_version: str = ""
    name: str = ""
    serial_number: str = ""
    identifier: str = ""
    address: str = ""
    sensors: dict[str, str | int | float | None] = dataclasses.field(
        default_factory=dict
    )
    rssi: int = 0
    connectable: bool = True

    def __init__(self) -> None:
        self._handler = HeavnOneProtocolHandler()
        self._send_queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._callbacks: dict[str, list[Callable[[HeavnOneData], None]]] = {}
        self._client: BleakClient | None = None
        self._ble_device: BLEDevice | None = None
        self._info_complete = asyncio.Event()
        self.sensors: dict[str, str | int | float | None] = {}
        self.uuid = uuid.uuid4()

    @property
    def handler(self) -> HeavnOneProtocolHandler:
        """Return the protocol handler."""
        return self._handler

    @property
    def ble_device(self) -> BLEDevice | None:
        """Return the last known BLEDevice."""
        return self._ble_device

    @property
    def connected(self) -> bool:
        """Return True if the BLE connection is up."""
        return self._client is not None and self._client.is_connected

    def poll_needed(self, last_poll_time: float | None) -> bool:
        """Return if poll is needed."""
        return False

    def handle_notify(self, handle: int, data: bytearray) -> None:
        """Parse '$'-framed notifications and dispatch to callbacks."""
        for frame in bytes(data).split(b"$"):
            if not frame:
                continue
            try:
                dataPoint = self._handler.handleResponse(b"$" + frame)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug(
                    "(%s) Failed to parse response %r: %s", self.address, frame, err
                )
                continue
            if dataPoint is None:
                continue

            for callback in self._callbacks.get(dataPoint.cmd, ()):
                try:
                    callback(dataPoint)
                except Exception:  # noqa: BLE001
                    _LOGGER.exception(
                        "(%s) Callback for %s failed", self.address, dataPoint.cmd
                    )

            if key := CMD_TO_SENSOR_KEY.get(dataPoint.cmd):
                self.sensors[key] = dataPoint.dataValue

            # specific data should be updated directly here.
            if dataPoint.cmd == self._handler.GET_NAME:
                self.name = dataPoint.dataValue
            elif dataPoint.cmd == self._handler.GET_SERIAL_NUMBER:
                self.serial_number = dataPoint.dataValue
            elif dataPoint.cmd == self._handler.GET_VERSION:
                self.sw_version = dataPoint.dataValue
            elif dataPoint.cmd == self._handler.GET_MAIN_PCB_FIRMWARE_VERSION:
                self.hw_version = dataPoint.dataValue

            if (
                self.name
                and self.serial_number
                and self.hw_version
                and self.sw_version
            ):
                self._info_complete.set()

            _LOGGER.debug("(%s) Got data: %s", self.address, dataPoint)

    def register_sensor_callback(
        self, cmdtype: str, callback: Callable[[HeavnOneData], None]
    ) -> None:
        """Register a callback to be fired when a response for cmdtype arrives."""
        self._callbacks.setdefault(cmdtype, []).append(callback)

    async def connect(self, device: BLEDevice) -> None:
        """Connect to the device and subscribe to the UART characteristic."""
        self._ble_device = device
        self._client = await establish_connection(
            BleakClient,
            device,
            self.address,
            disconnected_callback=self.handle_disconnect,
        )
        await self._client.start_notify(UART_READ_UUID, self.handle_notify)

    def status_query(self) -> None:
        """Queue a metrics request (called on manual entity refresh)."""
        self.queue_send(self._handler.reqGetMetrics())

    async def collect_device_info(self, timeout: float = DEVICE_INFO_TIMEOUT) -> None:
        """Query basic device info and wait until it has been received."""
        self._info_complete.clear()
        self.queue_send(self._handler.reqVersion())
        self.queue_send(self._handler.reqName())
        self.queue_send(self._handler.reqSerialNumber())
        self.queue_send(self._handler.reqHwVersion())

        sender = asyncio.create_task(self.send_loop())
        try:
            await asyncio.wait_for(self._info_complete.wait(), timeout)
        except TimeoutError:
            _LOGGER.warning(
                "(%s) Timed out waiting for device info "
                "(name=%r serial=%r hw=%r sw=%r)",
                self.address,
                self.name,
                self.serial_number,
                self.hw_version,
                self.sw_version,
            )
        finally:
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sender

    async def _collect_metrics(self) -> None:
        """Collect static info once, then poll metrics periodically."""
        handler = self._handler
        # One-time / slow-changing data
        self.queue_send(handler.reqGetSunCycleTime())
        self.queue_send(handler.reqGetSunDownAndDawn())
        self.queue_send(handler.reqCoffeeRelaxActivity())
        self.queue_send(handler.reqUtcTime())
        self.queue_send(handler.reqGetUtcOffset())
        self.queue_send(handler.reqGetPresence())
        self.queue_send(handler.reqGetLoadedPreset())
        self.queue_send(handler.reqGetAirQualityLED())
        self.queue_send(handler.reqGetGestureSensorsEnabled())
        self.queue_send(handler.reqGetBluetoothAutoOff())
        self.queue_send(handler.reqGetCoworkingMode())
        for side in range(len(handler.SIDES)):
            self.queue_send(handler.reqGetSideManual(side))
        while True:
            self.queue_send(handler.reqGetMetrics())
            self.queue_send(handler.reqAirQualityLED())
            self.queue_send(handler.reqLightSensor())
            self.queue_send(handler.reqGetManualModeState())
            self.queue_send(handler.reqGetMovement())
            self.queue_send(handler.reqButtonStates())
            self.queue_send(handler.reqQueryIntensity())
            self.queue_send(handler.reqGetLightOnTime())
            self.queue_send(handler.reqGetPoweredOnTime())
            await asyncio.sleep(METRICS_INTERVAL)

    async def run(self) -> None:
        """Run the send loop and metrics collection until disconnect."""
        tasks = {
            asyncio.create_task(self.send_loop()),
            asyncio.create_task(self._collect_metrics()),
        }
        try:
            done, pending = await asyncio.wait(
                tasks, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.gather(*pending)
            for task in done:
                if (exc := task.exception()) is not None:
                    raise exc
        finally:
            await self.disconnect()

    async def disconnect(self) -> None:
        """Stop notifications and disconnect."""
        client, self._client = self._client, None
        if client is not None and client.is_connected:
            with contextlib.suppress(BleakError):
                await client.stop_notify(UART_READ_UUID)
            with contextlib.suppress(BleakError):
                await client.disconnect()

    def handle_disconnect(self, client: BleakClient) -> None:
        """Handle an unexpected disconnect."""
        _LOGGER.warning("Device %s disconnected", client.address)
        self._client = None
        self.stop_loop()

    async def send_loop(self) -> None:
        """Write queued commands to the device until stopped."""
        while True:
            data = await self._send_queue.get()
            if data is None:
                break  # Let future end on shutdown
            if self._client is None or not self._client.is_connected:
                raise BleakError("Cannot send command: not connected")
            _LOGGER.debug('(%s) Sending: %s', self.address, data)
            await self._client.write_gatt_char(UART_WRITE_UUID, data, True)

    def stop_loop(self) -> None:
        """Stop the send loop."""
        _LOGGER.info('(%s) Stopping Bluetooth event loop', self.address)
        self._send_queue.put_nowait(None)

    def queue_send(self, data: bytes) -> None:
        """Queue a command to be sent to the device."""
        self._send_queue.put_nowait(data)

    def update_from_advertisement(
        self,
        ble_device: BLEDevice,
        advertisement: AdvertisementData,
    ) -> None:
        """Update the device reference and info from a new advertisement."""
        self._ble_device = ble_device
        self.rssi = ble_device.rssi
        if ble_device.name:
            self.name = ble_device.name

    @classmethod
    def fromDevice(cls, device: BLEDevice) -> HeavnOneDevice:
        """Create a HeavnOneDevice from a BLEDevice."""
        self = cls()
        self.name = device.name or device.address
        self.address = device.address
        self._ble_device = device

        return self


class HeavnOneBluetoothDeviceData:
    """Short-lived client used to probe a device during the config flow."""

    def __init__(
        self,
        logger: logging.Logger,
    ):
        super().__init__()
        self.logger = logger
        self._buffer = bytearray()
        self._event = asyncio.Event()
        self._lock = asyncio.Lock()
        self._handler = HeavnOneProtocolHandler()
        self._client: BleakClient | None = None
        self._address: str = ""

    @property
    def handler(self) -> HeavnOneProtocolHandler:
        """Return the protocol handler."""
        return self._handler

    def handle_notify(self, _: Any, data: bytearray) -> None:
        """Buffer command notifications from the device."""
        self._buffer += data
        self._event.set()

    def disconnect_on_missing_services(func: WrapFuncType) -> WrapFuncType:
        """Define a wrapper to disconnect on missing services and characteristics.

        This must be placed after the retry_bluetooth_connection_error
        decorator.
        """

        async def _async_disconnect_on_missing_services_wrap(
            self, *args: Any, **kwargs: Any
        ) -> None:
            try:
                return await func(self, *args, **kwargs)
            except (BleakServiceMissing, BleakCharacteristicMissing) as ex:
                _LOGGER.warning(
                    "%s: Missing service or characteristic, disconnecting to force refetch of GATT services: %s",
                    self._address,
                    ex,
                )
                await clear_cache(self._address)
                if self._client is not None and self._client.is_connected:
                    await self._client.disconnect()
                raise

        return cast(WrapFuncType, _async_disconnect_on_missing_services_wrap)

    def _parse_buffer(self) -> list[HeavnOneData]:
        """Parse all '$'-framed responses collected in the buffer."""
        results: list[HeavnOneData] = []
        for frame in bytes(self._buffer).split(b"$"):
            if not frame:
                continue
            try:
                data = self._handler.handleResponse(b"$" + frame)
            except Exception as err:  # noqa: BLE001
                self.logger.debug("Failed to parse response %r: %s", frame, err)
                continue
            if data is not None:
                results.append(data)
        return results

    async def _async_query(
        self,
        client: BleakClient,
        command: bytes,
        timeout: float = RESPONSE_TIMEOUT,
        idle: float = RESPONSE_IDLE_TIMEOUT,
    ) -> list[HeavnOneData]:
        """Send a command and collect all response frames.

        A single request can produce multiple notifications (e.g. the batched
        metrics query). Keep reading until no new notification arrives for
        `idle` seconds.
        """
        self._buffer = bytearray()
        self._event.clear()
        await client.write_gatt_char(UART_WRITE_UUID, command)

        try:
            await asyncio.wait_for(self._event.wait(), timeout)
        except TimeoutError:
            self.logger.warning(
                "No response to command %r within %.0fs", command, timeout
            )
            return []

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            prev_len = len(self._buffer)
            self._event.clear()
            try:
                await asyncio.wait_for(self._event.wait(), idle)
            except TimeoutError:
                if len(self._buffer) == prev_len:
                    break

        return self._parse_buffer()

    async def _query_value(
        self, client: BleakClient, command: bytes, cmd: str
    ) -> Any:
        """Return the dataValue of the first response matching cmd."""
        responses = await self._async_query(client, command)
        for data in responses:
            if data.cmd == cmd:
                return data.dataValue
        return None

    @disconnect_on_missing_services
    async def _read_device(
        self, client: BleakClient, device: HeavnOneDevice
    ) -> HeavnOneDevice:
        """Read serial number, versions and sensor metrics from the device."""
        try:
            await client.start_notify(UART_READ_UUID, self.handle_notify)
        except BleakError as err:
            raise BleakCharacteristicMissing(
                f"Cannot subscribe to {UART_READ_UUID}: {err}"
            ) from err

        try:
            serial = await self._query_value(
                client,
                self._handler.reqSerialNumber(),
                self._handler.GET_SERIAL_NUMBER,
            )
            if serial is None:
                raise BleakInvalidDevice(
                    "No response on serial number request - probably not an HEAVN One"
                )
            device.serial_number = str(serial)

            version = await self._query_value(
                client, self._handler.reqVersion(), self._handler.GET_VERSION
            )
            if version is not None:
                device.sw_version = str(version)

            for command in (
                self._handler.reqGetMetrics(),
                self._handler.reqLightSensor(),
            ):
                for data in await self._async_query(client, command):
                    key = CMD_TO_SENSOR_KEY.get(data.cmd)
                    if key is not None:
                        device.sensors[key] = data.dataValue
        finally:
            try:
                await client.stop_notify(UART_READ_UUID)
            except BleakError:
                pass

        return device

    async def update_device(self, ble_device: BLEDevice) -> HeavnOneDevice:
        """Connects to the device through BLE and retrieves relevant data"""
        async with self._lock:
            client = await establish_connection(
                BleakClient, ble_device, ble_device.name or ble_device.address
            )
            self._client = client
            self._address = ble_device.address

            device = HeavnOneDevice()
            device.name = ble_device.name or ble_device.address
            device.address = ble_device.address
            try:
                device = await self._read_device(client, device)
            finally:
                self._client = None
                try:
                    await client.disconnect()
                except BleakError:
                    pass

            return device
