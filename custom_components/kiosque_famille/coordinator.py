"""Coordinateur : interrogation nocturne, conservation des dernières valeurs, alertes.

Règles :
- une lecture en échec ne modifie rien (les dernières valeurs restent) ;
- un jour passé n'est jamais retiré (il constitue l'historique) ;
- un jour futur non réservé n'est retiré que si la lecture du mois est saine ;
- une lecture avec une activité ou une prestation non reconnue suspend les suppressions ;
- les titres sont calculés à partir des correspondances à chaque passage, donc un renommage
  s'applique aussi aux événements déjà présents.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import Booking, KiosqueClient, KiosqueError, ParseReport
from .const import (
    CONF_BASE_URL,
    CONF_CHILDREN,
    CONF_CODFAM,
    CONF_MDP,
    CONF_RULES,
    DOMAIN,
    EMPTY_RULES,
    FULL_DAY_PRESTATIONS,
    configured_children,
    excluded_person,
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
    """UID stable : enfant + date + type d'activité."""
    return hashlib.sha1(f"{child_id}|{key}".encode()).hexdigest() + "@kiosque-famille"


def base_name(kind: str, label: str, rules: dict[str, Any]) -> str:
    """Nom de base d'un événement : correspondance utilisateur (« titre ») ou nom par défaut."""
    low = label.casefold()
    for rule in rules.get("activites", []):
        titre = rule.get("titre")
        motif = str(rule.get("motif", "")).casefold()
        if titre and motif and motif in low:
            return titre
    return KIND_NAMES[kind]


def display_name(child_name: str, rules: dict[str, Any]) -> str:
    """Nom affiché d'un enfant : correspondance « enfants » (motif dans le libellé), sinon libellé."""
    low = child_name.casefold()
    for rule in rules.get("enfants", []):
        motif = str(rule.get("motif", "")).casefold()
        if motif and motif in low:
            return rule.get("nom") or child_name
    return child_name


def _part(prestations: list[str], pmap: dict[str, str]) -> str:
    full = FULL_DAY_PRESTATIONS | {p for p, v in pmap.items() if v == "journée"}
    half = HALF_DAY_PRESTATIONS | {p for p, v in pmap.items() if v == "demi-journée"}
    s = set(prestations)
    if s & full:
        return "journée"
    if s & half:
        return "demi-journée"
    if prestations:
        return "prestation " + ", ".join(sorted(prestations))
    return ""


def event_title(event: dict[str, Any], rules: dict[str, Any]) -> str:
    """Titre affiché, recalculé à chaque appel : un renommage s'applique immédiatement."""
    base = base_name(event["kind"], event.get("label", ""), rules)
    if event["kind"] == "cantine":
        return base
    part = _part(event["prestations"], rules.get("prestations", {}))
    return f"{base} – {part}" if part else base


def merge_month(
    events: dict[str, dict[str, Any]],
    child_id: str,
    year: int,
    month: int,
    bookings: list[Booking],
    today: date,
    allow_removal: bool,
) -> int:
    """Met à jour les événements d'un enfant pour un mois lu. Retourne le nombre retirés."""
    if not bookings:
        return 0  # lecture sans réservation : on ne supprime rien

    grouped: dict[str, dict[str, Any]] = {}
    for b in bookings:
        if b.day.year != year or b.day.month != month:
            continue
        key = f"{b.day.isoformat()}|{b.kind}"
        g = grouped.setdefault(key, {"date": b.day.isoformat(), "kind": b.kind, "label": b.label, "prestations": set()})
        g["prestations"].add(b.prestation)

    for key, g in grouped.items():
        events[key] = {
            "date": g["date"],
            "kind": g["kind"],
            "label": g["label"],
            "prestations": sorted(p for p in g["prestations"] if p),
            "uid": make_uid(child_id, key),
        }

    if not allow_removal:
        return 0

    removed = 0
    for key in list(events):
        e = events[key]
        d = date.fromisoformat(e["date"])
        if d.year == year and d.month == month and d >= today and key not in grouped:
            del events[key]
            removed += 1
    return removed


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
    return {"children": {}, "last_success": None, "last_error": None, "alertes": []}


class KiosqueCoordinator(DataUpdateCoordinator):
    """Données de toutes les activités par enfant, persistées dans le stockage HA."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, store: Store) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.entry = entry
        self._store = store
        self._unsub_night = None
        self.data = empty_data()

    def rules(self) -> dict[str, Any]:
        return self.entry.options.get(CONF_RULES, EMPTY_RULES)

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

    def _read_all(self, children: list[dict[str, str]], months: list[tuple[int, int]], rules: dict[str, Any]):
        """Lecture bloquante (hors boucle HA) : une seule session, fermée dans tous les cas."""
        client = KiosqueClient(
            self.entry.data[CONF_BASE_URL],
            self.entry.data[CONF_CODFAM],
            self.entry.data[CONF_MDP],
        )
        present: list[tuple[str, str]] = []
        results: dict[tuple[str, int, int], tuple[list[Booking], ParseReport]] = {}
        try:
            client.login()
            present = [(cid, lab) for cid, lab in client.list_children() if not excluded_person(lab, rules)]
            present_ids = {cid for cid, _ in present}
            for child in children:
                if child["id"] not in present_ids:
                    continue  # enfant absent du portail : on garde ses dernières valeurs
                for year, month in months:
                    results[(child["id"], year, month)] = client.read_month(child["id"], year, month, rules)
        finally:
            client.logout()
        return present, results

    def _keep_last(self, reason: str) -> dict[str, Any]:
        _LOGGER.warning("Portail Kiosque Famille non lu (%s) : dernières valeurs conservées", reason)
        self.data["last_error"] = reason
        return self.data

    def _notify(self) -> None:
        nid = f"{DOMAIN}_{self.entry.entry_id}"
        alerts = self.data.get("alertes", [])
        if alerts:
            message = "Structure du portail à vérifier :\n" + "\n".join(f"- {a}" for a in alerts)
            persistent_notification.async_create(self.hass, message, title="Kiosque Famille", notification_id=nid)
        else:
            persistent_notification.async_dismiss(self.hass, nid)

    async def _async_update_data(self) -> dict[str, Any]:
        today = dt_util.now().date()
        months = _months(today)
        children = configured_children(self.entry)
        rules = self.rules()

        try:
            present, readings = await self.hass.async_add_executor_job(self._read_all, children, months, rules)
        except KiosqueError as err:
            return self._keep_last(str(err))
        except Exception as err:  # noqa: BLE001
            return self._keep_last(type(err).__name__)

        present_ids = {cid for cid, _ in present}
        configured_ids = {c["id"] for c in children}
        alerts: list[str] = []
        missing = len(configured_ids - present_ids)
        if missing:
            alerts.append(f"{missing} enfant(s) configuré(s) absent(s) du portail : vérifier la configuration")
        extra = len(present_ids - configured_ids)
        if extra:
            alerts.append(f"{extra} enfant(s) présent(s) sur le portail mais non configuré(s)")

        for child in children:
            cid = child["id"]
            if cid not in present_ids:
                continue
            cdata = self.data["children"].setdefault(cid, {"name": child["name"], "events": {}})
            cdata["name"] = child["name"]
            for year, month in months:
                if (cid, year, month) not in readings:
                    continue
                bookings, report = readings[(cid, year, month)]
                label = f"{month:02d}/{year}"
                alerts.extend(report.alerts(label))
                merge_month(
                    cdata["events"], cid, year, month, bookings, today,
                    allow_removal=not report.blocks_removal(),
                )

        self.data["alertes"] = sorted(set(alerts))
        self._notify()
        self.data["last_success"] = dt_util.now().isoformat()
        self.data["last_error"] = None
        await self._store.async_save(self.data)
        return self.data
