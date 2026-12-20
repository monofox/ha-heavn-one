"""Config flow for the HEAVN One BLE integration."""

from __future__ import annotations

import dataclasses
import logging
from typing import Any

from .heavn import HeavnOneBluetoothDeviceData, HeavnOneDevice
from bleak import BleakError
import probatio

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS

from .const import DOMAIN, UART_SERVICE_UUID

_LOGGER = logging.getLogger(__name__)


@dataclasses.dataclass
class Discovery:
    """A discovered bluetooth device."""

    name: str
    discovery_info: BluetoothServiceInfoBleak
    device: HeavnOneDevice


def get_name(device: HeavnOneDevice) -> str:
    """Generate name with identifier for device."""

    return device.name or device.address


class HeavnOneDeviceUpdateError(Exception):
    """Custom error class for device updates."""


class HeavnOneConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for HEAVN One BLE."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovered_device: Discovery | None = None
        self._discovered_devices: dict[str, Discovery] = {}

    async def _get_device_data(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> HeavnOneDevice:
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, discovery_info.address
        )
        if ble_device is None:
            _LOGGER.debug("no ble_device in _get_device_data")
            raise HeavnOneDeviceUpdateError("No ble_device")

        device = HeavnOneBluetoothDeviceData(_LOGGER)

        try:
            data = await device.update_device(ble_device)
            data.name = (
                discovery_info.advertisement.local_name
                or ble_device.name
                or discovery_info.address
            )
            data.address = discovery_info.address
            data.identifier = discovery_info.advertisement.local_name or ""
        except BleakError as err:
            _LOGGER.error(
                "Error connecting to and getting data from %s: %s",
                discovery_info.address,
                err,
            )
            raise HeavnOneDeviceUpdateError("Failed getting device data") from err
        except Exception:
            _LOGGER.exception(
                "Unknown error occurred from %s", discovery_info.address
            )
            raise
        return data

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle the bluetooth discovery step."""
        _LOGGER.debug("Discovered BT device: %s", discovery_info)
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()

        try:
            device = await self._get_device_data(discovery_info)
        except HeavnOneDeviceUpdateError:
            return self.async_abort(reason="cannot_connect")
        except Exception:  # pylint: disable=broad-except  # noqa: BLE001
            return self.async_abort(reason="unknown")

        name = get_name(device)
        self.context["title_placeholders"] = {"name": name}
        self._discovered_device = Discovery(name, discovery_info, device)

        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm discovery."""
        if user_input is not None:
            return self.async_create_entry(
                title=self.context["title_placeholders"]["name"],
                data={
                    CONF_ADDRESS: self._discovered_device.discovery_info.address,
                },
            )

        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders=self.context["title_placeholders"],
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the user step to pick discovered device."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            discovery = self._discovered_devices[address]

            self.context["title_placeholders"] = {
                "name": discovery.name,
            }

            self._discovered_device = discovery

            return self.async_create_entry(
                title=discovery.name, data={CONF_ADDRESS: address}
            )

        current_addresses = self._async_current_ids()
        for discovery_info in async_discovered_service_info(self.hass):
            address = discovery_info.address
            if address in current_addresses or address in self._discovered_devices:
                continue

            # A HEAVN One either advertises the UART service UUID or a
            # local name starting with "HEAVN".
            local_name = discovery_info.advertisement.local_name or ""
            if not (
                UART_SERVICE_UUID.lower()
                in [u.lower() for u in discovery_info.service_uuids]
                or local_name.upper().startswith("HEAVN")
            ):
                continue

            _LOGGER.debug("Found HEAVN One candidate")
            _LOGGER.debug("Discovery address: %s", address)
            _LOGGER.debug("Man Data: %s", discovery_info.manufacturer_data)
            _LOGGER.debug("advertisement: %s", discovery_info.advertisement)
            _LOGGER.debug("device: %s", discovery_info.device)
            _LOGGER.debug("service data: %s", discovery_info.service_data)
            _LOGGER.debug("service uuids: %s", discovery_info.service_uuids)
            _LOGGER.debug("rssi: %s", discovery_info.rssi)
            try:
                device = await self._get_device_data(discovery_info)
            except HeavnOneDeviceUpdateError:
                _LOGGER.info("Could not get device data: %s", address)
                # try a different one
                continue
            except Exception:  # pylint: disable=broad-except  # noqa: BLE001
                return self.async_abort(reason="unknown")
            name = get_name(device)
            self._discovered_devices[address] = Discovery(name, discovery_info, device)

        if not self._discovered_devices:
            return self.async_abort(reason="no_devices_found")

        titles = {
            address: get_name(discovery.device)
            for (address, discovery) in self._discovered_devices.items()
        }
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_ADDRESS): probatio.In(titles),
                },
            ),
        )
