"""The HEAVN One BLE integration."""
from __future__ import annotations

import asyncio
import logging

from bleak import BleakError
from bleak_retry_connector import close_stale_connections_by_address

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_register_callback,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady

from .const import DOMAIN
from .heavn import HeavnOneDevice

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]

RECONNECT_DELAY = 30.0

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up HEAVN One BLE device from a config entry."""
    address = entry.data.get(CONF_ADDRESS) or entry.unique_id
    if not address:
        _LOGGER.error("Config entry %s has no device address", entry.entry_id)
        return False
    await close_stale_connections_by_address(address)

    ble_device = bluetooth.async_ble_device_from_address(hass, address)
    if not ble_device:
        raise ConfigEntryNotReady(
            f"Could not find HEAVN One device with address {address}"
        )

    device = HeavnOneDevice.fromDevice(ble_device)
    try:
        await device.connect(ble_device)
    except BleakError as err:
        raise ConfigEntryNotReady(
            f"Could not connect to HEAVN One at {address}"
        ) from err
    await device.collect_device_info()
    _LOGGER.info(
        "(%s) Device information collected, serial: %s",
        device.address,
        device.serial_number,
    )

    # Keep the BLEDevice reference updated so reconnects can use a fresh one
    @callback
    def async_update_ble_device(
        service_info: BluetoothServiceInfoBleak, change: BluetoothChange
    ) -> None:
        """Update the BLEDevice."""
        _LOGGER.debug("(%s) New BLE device found", service_info.address)
        device.update_from_advertisement(
            service_info.device, service_info.advertisement
        )

    entry.async_on_unload(
        async_register_callback(
            hass,
            async_update_ble_device,
            BluetoothCallbackMatcher(address=address),
            BluetoothScanningMode.ACTIVE,
        )
    )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = device

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_create_background_task(
        hass,
        _async_device_loop(hass, device, address),
        f"{DOMAIN}-{address}",
    )

    return True


async def _async_device_loop(
    hass: HomeAssistant, device: HeavnOneDevice, address: str
) -> None:
    """Keep the device connected and running, reconnecting on failure."""
    while True:
        try:
            if not device.connected:
                ble_device = device.ble_device or (
                    bluetooth.async_ble_device_from_address(hass, address)
                )
                if ble_device is None:
                    _LOGGER.debug(
                        "(%s) No BLE device available, retrying in %.0fs",
                        address,
                        RECONNECT_DELAY,
                    )
                    await asyncio.sleep(RECONNECT_DELAY)
                    continue
                await device.connect(ble_device)
            await device.run()
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("(%s) Device loop error: %s", address, err)
            await device.disconnect()
        await asyncio.sleep(RECONNECT_DELAY)


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        device: HeavnOneDevice | None = hass.data[DOMAIN].pop(entry.entry_id, None)
        if device is not None:
            await device.disconnect()

    return unload_ok
