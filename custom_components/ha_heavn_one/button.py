"""Support for HEAVN One BLE buttons."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .entity import HeavnOneEntity
from .heavn import HeavnOneDevice

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class HeavnOneButtonEntityDescription(ButtonEntityDescription):
    """Describes a HEAVN One button entity."""

    command: str


BUTTONS: tuple[HeavnOneButtonEntityDescription, ...] = (
    HeavnOneButtonEntityDescription(
        key="power", translation_key="power", command="reqTogglePower"
    ),
    HeavnOneButtonEntityDescription(
        key="coffee", translation_key="coffee", command="reqToggleCoffee"
    ),
    HeavnOneButtonEntityDescription(
        key="relax", translation_key="relax", command="reqToggleRelax"
    ),
    HeavnOneButtonEntityDescription(
        key="left", translation_key="left", command="reqToggleLeft"
    ),
    HeavnOneButtonEntityDescription(
        key="right", translation_key="right", command="reqToggleRight"
    ),
    HeavnOneButtonEntityDescription(
        key="bio", translation_key="bio", command="reqToggleBio"
    ),
    HeavnOneButtonEntityDescription(
        key="sync_clock", translation_key="sync_clock", command=""
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device: HeavnOneDevice = hass.data[DOMAIN][entry.entry_id]

    async_add_entities(
        HeavnOneButton(device, entry, description) for description in BUTTONS
    )


class HeavnOneButton(HeavnOneEntity, ButtonEntity):
    """Button entity simulating a physical button press on the lamp."""

    entity_description: HeavnOneButtonEntityDescription

    def __init__(
        self,
        device: HeavnOneDevice,
        entry: ConfigEntry,
        entity_description: HeavnOneButtonEntityDescription,
    ) -> None:
        """Initialize the button entity."""
        super().__init__(
            device, entry, entity_description, unique_id_suffix=entity_description.key
        )

    async def async_press(self) -> None:
        """Handle the button press: simulate the physical button on the lamp."""
        _LOGGER.debug("(%s) Button %s pressed", self.device.address, self.entity_description.key)
        if self.entity_description.key == "sync_clock":
            handler = self.device.handler
            utc_offset = dt_util.now().utcoffset()
            offset_hours = (
                round(utc_offset.total_seconds() / 3600) if utc_offset else 0
            )
            self.device.queue_send(handler.reqSetUtcTime())
            self.device.queue_send(handler.reqSetUtcOffset(offset_hours))
            self.device.queue_send(handler.reqSetSunCycleTime())
            return
        command = getattr(
            self.device.handler, self.entity_description.command
        )()
        self.device.queue_send(command)
