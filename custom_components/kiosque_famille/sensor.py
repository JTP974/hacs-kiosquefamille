"""Capteurs par enfant et capteur de connexion au portail."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_CHILDREN, DOMAIN
from .coordinator import ALSH_KINDS, KiosqueCoordinator, child_device_info, child_key


def _dates(events: dict[str, dict[str, Any]], kinds: tuple[str, ...] | set[str]) -> list[date]:
    return [date.fromisoformat(e["date"]) for e in events.values() if e["kind"] in kinds]


def _in_month(d: date, today: date) -> bool:
    return d.year == today.year and d.month == today.month


def _alsh_month(events, today: date):
    return sum(1 for d in _dates(events, ALSH_KINDS) if _in_month(d, today))


def _alsh_next(events, today: date):
    return min((d for d in _dates(events, ALSH_KINDS) if d >= today), default=None)


def _alsh_today(events, today: date):
    return "oui" if any(d == today for d in _dates(events, ALSH_KINDS)) else "non"


def _cantine_month(events, today: date):
    return sum(1 for d in _dates(events, ("cantine",)) if _in_month(d, today))


CHILD_SENSORS: list[tuple[str, str, Callable, SensorDeviceClass | None]] = [
    ("alsh_mois", "Jours de centre ce mois-ci", _alsh_month, None),
    ("alsh_prochain", "Prochain jour de centre", _alsh_next, SensorDeviceClass.DATE),
    ("alsh_aujourdhui", "Centre aujourd'hui", _alsh_today, None),
    ("cantine_mois", "Jours de cantine ce mois-ci", _cantine_month, None),
]


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: KiosqueCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [KiosqueConnectionSensor(coordinator, entry.entry_id)]
    for child in entry.data.get(CONF_CHILDREN, []):
        for key, name, fn, device_class in CHILD_SENSORS:
            entities.append(
                KiosqueChildSensor(coordinator, entry.entry_id, child["id"], child["name"], key, name, fn, device_class)
            )
    async_add_entities(entities)


class KiosqueChildSensor(CoordinatorEntity[KiosqueCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: KiosqueCoordinator,
        entry_id: str,
        child_id: str,
        child_name: str,
        key: str,
        name: str,
        fn: Callable,
        device_class: SensorDeviceClass | None,
    ) -> None:
        super().__init__(coordinator)
        self._child_id = child_id
        self._fn = fn
        self._attr_name = name
        self._attr_unique_id = f"{entry_id}_{child_key(child_id)}_{key}"
        self._attr_device_class = device_class
        self._attr_device_info = child_device_info(entry_id, child_id, child_name)

    @property
    def native_value(self):
        child = self.coordinator.data["children"].get(self._child_id, {})
        return self._fn(child.get("events", {}), dt_util.now().date())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        # Dernière lecture réussie : reste affichée si le portail est injoignable
        return {"dernière mise à jour": self.coordinator.data.get("last_success")}


class KiosqueConnectionSensor(CoordinatorEntity[KiosqueCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Connexion au portail"

    def __init__(self, coordinator: KiosqueCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_connexion"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Kiosque Famille",
            manufacturer="Kiosque Famille",
        )

    @property
    def native_value(self) -> str:
        if self.coordinator.data.get("last_error"):
            return "erreur"
        if self.coordinator.data.get("alertes"):
            return "à vérifier"
        return "ok"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "dernière réussite": self.coordinator.data.get("last_success"),
            "dernière erreur": self.coordinator.data.get("last_error"),
            "alertes": self.coordinator.data.get("alertes", []),
        }
