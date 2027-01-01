"""Accès en lecture seule au portail Kiosque Famille.

Aucune fonction d'écriture : seules des requêtes de lecture sont envoyées.
Aucun identifiant ni mot de passe n'est journalisé.
"""
from __future__ import annotations

import html as html_lib
import http.cookiejar
import logging
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from .const import IGNORE, KNOWN_IGNORED_PRESTATIONS, KNOWN_PRESTATIONS

_LOGGER = logging.getLogger(__name__)

ENC = "iso-8859-1"
TIMEOUT = 30
LABEL_MAX = 60


class KiosqueError(Exception):
    """Le portail n'a pas pu être lu. Le message ne contient aucun identifiant."""


class KiosqueAuthError(KiosqueError):
    """Connexion refusée, ou session déjà ouverte sur le compte."""


@dataclass(frozen=True)
class Booking:
    """Une prestation réservée sur un jour."""

    day: date
    kind: str  # "mercredi" | "hiver" | "noel" | "cantine"
    prestation: str  # code de prestation du portail
    label: str = ""  # libellé d'activité tel que lu (tronqué)


@dataclass
class ParseReport:
    """Ce qui a été lu dans une page mensuelle, pour détecter un changement de structure."""

    day_blocks: int = 0
    days_with_field: int = 0
    unknown_labels: dict[str, int] = field(default_factory=dict)
    unknown_prestations: set[str] = field(default_factory=set)

    def blocks_removal(self) -> bool:
        """Vrai si la lecture est trop incertaine pour retirer des événements futurs."""
        return bool(
            self.unknown_labels
            or self.unknown_prestations
            or (self.day_blocks and not self.days_with_field)
        )

    def alerts(self, month_label: str) -> list[str]:
        out: list[str] = []
        if self.day_blocks == 0:
            out.append(f"aucun jour lu pour {month_label} : structure du portail changée ?")
        elif self.days_with_field == 0:
            out.append(f"jours sans champ de réservation pour {month_label} : structure changée ?")
        for label in sorted(self.unknown_labels):
            out.append(f"activité non reconnue « {label} » : ajouter une correspondance")
        for item in sorted(self.unknown_prestations):
            out.append(f"prestation non reconnue ({item}) : ajouter une correspondance")
        if self.blocks_removal():
            out.append(f"suppressions suspendues pour {month_label} tant que l'anomalie persiste")
        return out


def _clean(text: str) -> str:
    return html_lib.unescape(text).replace("\xa0", " ").strip()


def _short(text: str) -> str:
    return _clean(text)[:LABEL_MAX]


_NOEL_RE = re.compile(r"\bALSH\s+NO[EË]L\b")
_MERCREDI_RE = re.compile(r"\bALSH\s+MERCREDI\b")
_HIVER_RE = re.compile(r"\bALSH\s+HIVER\b")

_SELECT_RE = re.compile(r'<select[^>]*\bid="codenf_calend"[^>]*>(.*?)</select>', re.S)
_OPTION_RE = re.compile(r'<option[^>]*\bvalue="([^"]*)"[^>]*>([^<]*)</option>')

_LABEL_SPAN_RE = re.compile(r'<span class="calendusa_line_id_lib">([^<]+)<')
_LABEL_DIV_RE = re.compile(r'<div class="soustitre">([^<]+)</div>')
_DAY_RE = re.compile(r'<div class="calendusa_day_data[^"]*"[^>]*>(.*?)</div></div>', re.S)
_JOUR_RE = re.compile(r'name="jour_([A-Za-z0-9_]+)" id="[^"]*" value="(\d{8})"')


def _builtin_kind(label: str) -> str | None:
    up = label.upper()
    if "RESTAURATION SCOLAIRE" in up:
        return "cantine"
    if _MERCREDI_RE.search(up):
        return "mercredi"
    if _HIVER_RE.search(up):
        return "hiver"
    if _NOEL_RE.search(up):
        return "noel"
    return None


def classify(label: str, activites: list[dict[str, Any]]) -> str | None:
    """Type d'une activité : d'abord les correspondances de l'utilisateur, puis les mots-clés intégrés."""
    low = label.casefold()
    for rule in activites:
        motif = str(rule.get("motif", "")).casefold()
        if motif and motif in low:
            return rule.get("type")
    return _builtin_kind(label)


def parse_children(html: str) -> list[tuple[str, str]]:
    """Liste (valeur, libellé) du sélecteur d'enfants codenf_calend."""
    m = _SELECT_RE.search(html)
    if not m:
        return []
    out = []
    for value, label in _OPTION_RE.findall(m.group(1)):
        value = value.strip()
        label = _clean(label)
        if value and label:
            out.append((value, label))
    return out


def parse_bookings(html: str, rules: dict[str, Any]) -> tuple[list[Booking], ParseReport]:
    """Jours réservés d'un mois, et rapport de lecture."""
    activites = rules.get("activites", [])
    pmap = rules.get("prestations", {})
    report = ParseReport()

    labels: list[tuple[int, str]] = []
    for m in _LABEL_SPAN_RE.finditer(html):
        labels.append((m.start(), _clean(m.group(1))))
    for m in _LABEL_DIV_RE.finditer(html):
        labels.append((m.start(), _clean(m.group(1))))
    labels.sort()

    out: list[Booking] = []
    seen: set[tuple[date, str, str]] = set()
    for m in _DAY_RE.finditer(html):
        report.day_blocks += 1
        body = m.group(1)
        j = _JOUR_RE.search(body)
        if not j:
            continue  # jour fermé : pas de champ jour_
        report.days_with_field += 1

        label = next((t for p, t in reversed(labels) if p < m.start()), "")
        kind = classify(label, activites)
        if kind is None:
            short = _short(label) or "(sans libellé)"
            report.unknown_labels[short] = report.unknown_labels.get(short, 0) + 1
            continue
        if kind == IGNORE or 'alt="present"' not in body:
            continue  # activité ignorée, ou jour non réservé

        parts = j.group(1).split("_")
        prest = parts[1] if len(parts) > 1 else ""
        if pmap.get(prest) == IGNORE or prest in KNOWN_IGNORED_PRESTATIONS.get(kind, set()):
            continue
        if kind != "cantine" and prest not in KNOWN_PRESTATIONS.get(kind, set()) and prest not in pmap:
            report.unknown_prestations.add(f"{kind} {prest}")
            if kind == "mercredi":
                continue  # un mercredi dont la prestation est inconnue n'est pas affiché

        day = datetime.strptime(j.group(2), "%Y%m%d").date()
        key = (day, kind, prest)
        if key in seen:
            continue
        seen.add(key)
        out.append(Booking(day, kind, prest, _short(label)))
    return out, report


class KiosqueClient:
    """Session de lecture sur le portail. Une seule session par compte : à fermer."""

    def __init__(self, base_url: str, codfam: str, mdp: str) -> None:
        self._base = base_url.rstrip("/")
        self._codfam = codfam
        self._mdp = mdp
        self._opener: urllib.request.OpenerDirector | None = None
        self._action: str | None = None

    def _get(self, url: str) -> str:
        with self._opener.open(url, timeout=TIMEOUT) as r:
            return r.read().decode(ENC, errors="replace")

    def _post(self, url: str, fields: dict[str, str]) -> str:
        data = urllib.parse.urlencode(fields, encoding=ENC).encode(ENC)
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        with self._opener.open(req, timeout=TIMEOUT) as r:
            return r.read().decode(ENC, errors="replace")

    def login(self) -> None:
        jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        login_url = self._base + "/portail/portail_de_fond.php"
        self._get(login_url)

        # Même vérification que le bouton « Connexion » du site
        queue = self._post(
            urllib.parse.urljoin(login_url, "file_attente_data.php"),
            {"task": "VerifListeAttente", "personne": self._codfam, "mdp": self._mdp},
        )
        m = re.search(r'"status"\s*:\s*"?(\d+)', queue)
        if m and m.group(1) == "1":
            raise KiosqueAuthError("session déjà ouverte sur le compte")

        action = urllib.parse.urljoin(login_url, "../moncompte/fr_fiche_famille.php")
        self._action = action
        self._post(action, {"codfam": self._codfam, "mdp": self._mdp, "cookies_tc": "1"})
        home = self._post(action, {"tr": "0"})
        if "Visualiser mes réservations" not in home and "Bienvenue" not in home:
            raise KiosqueAuthError("connexion refusée")

    def logout(self) -> None:
        if self._opener is None or self._action is None:
            return
        try:
            self._get(urllib.parse.urljoin(self._action, "sorti.php"))
        except Exception:  # noqa: BLE001 - la déconnexion ne doit pas masquer la lecture
            _LOGGER.warning("Déconnexion du portail non confirmée")
        finally:
            self._action = None

    def _require_session(self) -> str:
        if self._action is None:
            raise KiosqueError("pas de session ouverte")
        return self._action

    def list_children(self) -> list[tuple[str, str]]:
        action = self._require_session()
        html = self._post(action, {"tr": "3013", "edit_mode": "1", "mode_calend": "0"})
        return parse_children(html)

    def read_month(self, child_id: str, year: int, month: int, rules: dict[str, Any]):
        action = self._require_session()
        html = self._post(action, {
            "tr": "3013",
            "edit_mode": "1",
            "mode_calend": "0",
            "codenf_calend": child_id,
            "mois": str(month),
            "year": str(year),
            "anneecou_calend": "1",
        })
        return parse_bookings(html, rules)
