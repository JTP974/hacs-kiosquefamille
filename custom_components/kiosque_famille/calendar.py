"""Calendriers : « Centre de loisirs » par enfant, et « Cantine » commun à tous les enfants."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_CHILDREN, DOMAIN
from .coordinator import (
    ALSH_KINDS,
    KiosqueCoordinator,
    base_name,
    display_name,
    child_device_info,
    child_key,
    event_title,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: KiosqueCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[CalendarEntity] = [
        KiosqueAlshCalendar(coordinator, entry.entry_id, child["id"], child["name"])
        for child in entry.data.get(CONF_CHILDREN, [])
    ]
    entities.append(KiosqueCantineCalendar(coordinator, entry))
    async_add_entities(entities)


def _to_event(e: dict, summary: str, uid_suffix: str = "") -> CalendarEvent:
    day = date.fromisoformat(e["date"])
    return CalendarEvent(
        summary=summary,
        start=day,
        end=day + timedelta(days=1),
        uid=e["uid"],
    )


class KiosqueAlshCalendar(CoordinatorEntity[KiosqueCoordinator], CalendarEntity):
    """Un événement journée entière par jour de centre réservé, pour un enfant."""

    _attr_has_entity_name = True
    _attr_name = "Centre de loisirs"

    def __init__(self, coordinator: KiosqueCoordinator, entry_id: str, child_id: str, child_name: str) -> None:
        super().__init__(coordinator)
        self._child_id = child_id
        self._attr_unique_id = f"{entry_id}_{child_key(child_id)}_alsh"
        self._attr_device_info = child_device_info(entry_id, child_id, child_name)

    def _events(self) -> list[CalendarEvent]:
        child = self.coordinator.data["children"].get(self._child_id, {})
        rules = self.coordinator.rules()
        out: list[CalendarEvent] = []
        for e in child.get("events", {}).values():
            if e["kind"] not in ALSH_KINDS:
                continue
            ev = _to_event(e, event_title(e, rules))
            ev.description = "Prestation(s) : " + ", ".join(e["prestations"])
            out.append(ev)
        out.sort(key=lambda ev: ev.start)
        return out

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        start, end = start_date.date(), end_date.date()
        return [ev for ev in self._events() if ev.start < end and ev.end > start]

    @property
    def event(self) -> CalendarEvent | None:
        today = dt_util.now().date()
        for ev in self._events():
            if ev.end > today:
                return ev
        return None


class KiosqueCantineCalendar(CoordinatorEntity[KiosqueCoordinator], CalendarEntity):
    """Calendrier cantine commun : un événement par enfant et par jour réservé."""

    _attr_has_entity_name = True
    _attr_name = "Cantine"

    def __init__(self, coordinator: KiosqueCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._configured = {c["id"] for c in entry.data.get(CONF_CHILDREN, [])}
        self._attr_unique_id = f"{entry.entry_id}_cantine"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Kiosque Famille",
            manufacturer="Kiosque Famille",
        )

    def _events(self) -> list[CalendarEvent]:
        rules = self.coordinator.rules()
        out: list[CalendarEvent] = []
        for cid, child in self.coordinator.data["children"].items():
            if cid not in self._configured:
                continue  # enfant retiré de la configuration : on ne l'affiche plus
            name = display_name(child.get("name", ""), rules)
            for e in child.get("events", {}).values():
                if e["kind"] != "cantine":
                    continue
                base = base_name("cantine", e.get("label", ""), rules)
                out.append(_to_event(e, f"{base} – {name}" if name else base))
        out.sort(key=lambda ev: (ev.start, ev.summary))
        return out

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        start, end = start_date.date(), end_date.date()
        return [ev for ev in self._events() if ev.start < end and ev.end > start]

    @property
    def event(self) -> CalendarEvent | None:
        today = dt_util.now().date()
        for ev in self._events():
            if ev.end > today:
                return ev
        return None
