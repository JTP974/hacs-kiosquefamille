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
from dataclasses import dataclass
from datetime import date, datetime

from .const import MERCREDI_PRESTATIONS

_LOGGER = logging.getLogger(__name__)

ENC = "iso-8859-1"
TIMEOUT = 30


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


def _clean(text: str) -> str:
    return html_lib.unescape(text).replace("\xa0", " ").strip()


_NOEL_RE = re.compile(r"\bALSH\s+NO[EË]L\b")
_MERCREDI_RE = re.compile(r"\bALSH\s+MERCREDI\b")
_HIVER_RE = re.compile(r"\bALSH\s+HIVER\b")

_SELECT_RE = re.compile(r'<select[^>]*\bid="codenf_calend"[^>]*>(.*?)</select>', re.S)
_OPTION_RE = re.compile(r'<option[^>]*\bvalue="([^"]*)"[^>]*>([^<]*)</option>')

_LABEL_SPAN_RE = re.compile(r'<span class="calendusa_line_id_lib">([^<]+)<')
_LABEL_DIV_RE = re.compile(r'<div class="soustitre">([^<]+)</div>')
_DAY_RE = re.compile(r'<div class="calendusa_day_data[^"]*"[^>]*>(.*?)</div></div>', re.S)
_JOUR_RE = re.compile(r'name="jour_([A-Za-z0-9_]+)" id="[^"]*" value="(\d{8})"')


def classify(label: str) -> str | None:
    """Associe un libellé d'activité à un type, par mots-clés (pas d'identifiant)."""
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


def parse_bookings(html: str) -> list[Booking]:
    """Jours réservés (état « présent ») d'un mois, toutes activités confondues."""
    labels: list[tuple[int, str]] = []
    for m in _LABEL_SPAN_RE.finditer(html):
        labels.append((m.start(), _clean(m.group(1))))
    for m in _LABEL_DIV_RE.finditer(html):
        labels.append((m.start(), _clean(m.group(1))))
    labels.sort()

    out: list[Booking] = []
    seen: set[tuple[date, str, str]] = set()
    for m in _DAY_RE.finditer(html):
        body = m.group(1)
        j = _JOUR_RE.search(body)
        if not j:
            continue  # jour fermé : pas de champ jour_
        if 'alt="present"' not in body:
            continue  # non réservé
        label = next((t for p, t in reversed(labels) if p < m.start()), "")
        kind = classify(label)
        if kind is None:
            continue
        parts = j.group(1).split("_")
        prestation = parts[1] if len(parts) > 1 else ""
        if kind == "mercredi" and prestation not in MERCREDI_PRESTATIONS:
            continue
        day = datetime.strptime(j.group(2), "%Y%m%d").date()
        key = (day, kind, prestation)
        if key in seen:
            continue
        seen.add(key)
        out.append(Booking(day, kind, prestation))
    return out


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

    def read_month(self, child_id: str, year: int, month: int) -> list[Booking]:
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
        return parse_bookings(html)
