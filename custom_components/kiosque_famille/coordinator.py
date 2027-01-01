"""Coordinateur : interrogation nocturne et conservation des dernières valeurs.

Règles :
- une lecture en échec ne modifie rien (les dernières valeurs restent) ;
- un jour futur non réservé dans une lecture réussie est retiré du calendrier ;
- un jour passé n'est jamais retiré (il constitue l'historique) ;
- si une lecture ne renvoie aucune réservation, on ne supprime rien.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import Booking, KiosqueClient, KiosqueError
from .const import (
    CONF_BASE_URL,
    CONF_CHILDREN,
    CONF_CODFAM,
    CONF_MDP,
    DOMAIN,
    FULL_DAY_PRESTATIONS,
    HALF_DAY_PRESTATIONS,
    NIGHT_HOUR,
    NIGHT_MINUTE,
)

_LOGGER = logging.getLogger(__name__)

ALSH_KINDS = ("mercredi", "hiver", "noel")
KIND_NAMES = {
    "mercredi": "ALSH mercredi",
    "hiver": "ALSH vacances d'hiver",
    "noel": "ALSH vacances de Noël",
    "cantine": "Cantine",
}


def child_key(child_id: str) -> str:
    """Empreinte courte de l'identifiant interne (n'apparaît pas en clair)."""
    return hashlib.sha1(child_id.encode()).hexdigest()[:10]


def make_uid(child_id: str, key: str) -> str:
    """UID stable : enfant + date + activité."""
    return hashlib.sha1(f"{child_id}|{key}".encode()).hexdigest() + "@kiosque-famille"


def make_title(kind: str, prestations: list[str]) -> str:
    base = KIND_NAMES[kind]
    if kind == "cantine":
        return base
    s = set(prestations)
    if s & FULL_DAY_PRESTATIONS:
        part = "journée"
    elif s & HALF_DAY_PRESTATIONS:
        part = "demi-journée"
    else:
        part = "prestation " + ", ".join(sorted(prestations))
    return f"{base} – {part}"


def merge_month(
    events: dict[str, dict[str, Any]],
    child_id: str,
    year: int,
    month: int,
    bookings: list[Booking],
    today: date,
) -> None:
    """Met à jour les événements d'un enfant pour un mois lu avec succès."""
    if not bookings:
        # Lecture sans aucune réservation : trop ambigu pour supprimer quoi que ce soit.
        return

    grouped: dict[str, dict[str, Any]] = {}
    for b in bookings:
        if b.day.year != year or b.day.month != month:
            continue
        key = f"{b.day.isoformat()}|{b.kind}"
        g = grouped.setdefault(key, {"date": b.day.isoformat(), "kind": b.kind, "prestations": set()})
        g["prestations"].add(b.prestation)

    for key, g in grouped.items():
        prestations = sorted(p for p in g["prestations"] if p)
        events[key] = {
            "date": g["date"],
            "kind": g["kind"],
            "prestations": prestations,
            "title": make_title(g["kind"], prestations),
            "uid": make_uid(child_id, key),
        }

    for key in list(events):
        e = events[key]
        d = date.fromisoformat(e["date"])
        if d.year == year and d.month == month and d >= today and key not in grouped:
            del events[key]


def child_device_info(entry_id: str, child_id: str, child_name: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_{child_key(child_id)}")},
        name=child_name,
        manufacturer="Kiosque Famille",
    )


def _months(today: date) -> list[tuple[int, int]]:
    """Mois courant et mois suivant (les réservations sont ouvertes à l'avance)."""
    nxt = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    return [(today.year, today.month), (nxt.year, nxt.month)]


def empty_data() -> dict[str, Any]:
    return {"children": {}, "last_success": None, "last_error": None}


class KiosqueCoordinator(DataUpdateCoordinator):
    """Données de toutes les activités par enfant, persistées dans le stockage HA."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, store: Store) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.entry = entry
        self._store = store
        self._unsub_night = None
        self.data = empty_data()

    async def async_load(self) -> None:
        stored = await self._store.async_load()
        if stored:
            self.data = {**empty_data(), **stored}

    def async_start_night_refresh(self) -> None:
        self._unsub_night = async_track_time_change(
            self.hass, self._async_night_refresh, hour=NIGHT_HOUR, minute=NIGHT_MINUTE, second=0
        )

    async def _async_night_refresh(self, _now) -> None:
        await self.async_refresh()

    def async_stop(self) -> None:
        if self._unsub_night is not None:
            self._unsub_night()
            self._unsub_night = None

    def _read_all(self, children: list[dict[str, str]], months: list[tuple[int, int]]):
        """Lecture bloquante (exécutée hors boucle HA) : une seule session."""
        client = KiosqueClient(
            self.entry.data[CONF_BASE_URL],
            self.entry.data[CONF_CODFAM],
            self.entry.data[CONF_MDP],
        )
        results: dict[tuple[str, int, int], list[Booking]] = {}
        try:
            client.login()
            for child in children:
                for year, month in months:
                    results[(child["id"], year, month)] = client.read_month(child["id"], year, month)
        finally:
            client.logout()
        return results

    def _keep_last(self, reason: str) -> dict[str, Any]:
        _LOGGER.warning("Portail Kiosque Famille non lu (%s) : dernières valeurs conservées", reason)
        self.data["last_error"] = reason
        return self.data

    async def _async_update_data(self) -> dict[str, Any]:
        today = dt_util.now().date()
        months = _months(today)
        children = self.entry.data.get(CONF_CHILDREN, [])

        try:
            readings = await self.hass.async_add_executor_job(self._read_all, children, months)
        except KiosqueError as err:
            return self._keep_last(str(err))
        except Exception as err:  # noqa: BLE001
            return self._keep_last(type(err).__name__)

        for child in children:
            cid = child["id"]
            cdata = self.data["children"].setdefault(cid, {"name": child["name"], "events": {}})
            cdata["name"] = child["name"]
            for year, month in months:
                merge_month(cdata["events"], cid, year, month, readings[(cid, year, month)], today)

        self.data["last_success"] = dt_util.now().isoformat()
        self.data["last_error"] = None
        await self._store.async_save(self.data)
        return self.data
