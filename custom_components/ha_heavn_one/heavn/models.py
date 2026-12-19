from __future__ import annotations
import asyncio
import dataclasses
import logging
import time

from typing import Any, Callable, TypeVar, cast

from bleak import BleakClient, BleakError
from bleak.backends.device import BLEDevice
from bleak_retry_connector import clear_cache, establish_connection

from .handler import HeavnOneData, HeavnOneProtocolHandler

_LOGGER = logging.getLogger(__name__)

WrapFuncType = TypeVar("WrapFuncType", bound=Callable[..., Any])

class BleakCharacteristicMissing(BleakError):
    """Raised when a characteristic is missing from a service."""


class BleakServiceMissing(BleakError):
    """Raised when a service is missing."""

class BleakInvalidDevice(BleakError):
    """Raised when the found device is probably not an HeavnOne"""

UART_WRITE_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
UART_READ_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

RESPONSE_TIMEOUT = 10.0
RESPONSE_IDLE_TIMEOUT = 1.0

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
    """Response data with information about the HEAVN One device"""

    hw_version: str = ""
    sw_version: str = ""
    name: str = ""
    serial_number: str = ""
    identifier: str = ""
    address: str = ""
    sensors: dict[str, str | int | float | None] = dataclasses.field(
        default_factory=lambda: {}
    )

class HeavnOneBluetoothDeviceData:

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
            except Exception as err:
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
            device.name = ble_device.name or ""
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

    async def async_send_command(self, ble_device: BLEDevice, command: bytes) -> None:
        """Connect to the device and write a single command."""
        async with self._lock:
            client = await establish_connection(
                BleakClient, ble_device, ble_device.name or ble_device.address
            )
            self._client = client
            self._address = ble_device.address
            try:
                await client.write_gatt_char(UART_WRITE_UUID, command)
            finally:
                self._client = None
                try:
                    await client.disconnect()
                except BleakError:
                    pass
