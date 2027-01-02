"""Configuration : identifiants du portail, choix des enfants, correspondances (options)."""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import KiosqueAuthError, KiosqueClient, KiosqueError
from .const import (
    CONF_BASE_URL,
    CONF_CHILDREN,
    CONF_CODFAM,
    CONF_MDP,
    CONF_RULES,
    DEFAULT_BASE_URL,
    DOMAIN,
    EMPTY_RULES,
    VALID_PRESTATION_VALUES,
    VALID_RULE_TYPES,
    configured_children,
    excluded_person,
)

_LOGGER = logging.getLogger(__name__)


def _probe(base_url: str, codfam: str, mdp: str) -> list[tuple[str, str]]:
    """Connexion puis liste des enfants du sélecteur. Session fermée dans tous les cas."""
    client = KiosqueClient(base_url, codfam, mdp)
    try:
        client.login()
        return client.list_children()
    finally:
        client.logout()


def parse_rules(text: str) -> dict[str, Any]:
    """Valide le JSON des correspondances. Lève ValueError si la structure est incorrecte."""
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("objet attendu")

    exclure_in = data.get("exclure", [])
    if not isinstance(exclure_in, list) or not all(isinstance(m, str) and m.strip() for m in exclure_in):
        raise ValueError("« exclure » doit être une liste de textes")
    exclure = [m.strip() for m in exclure_in]

    enfants_in = data.get("enfants", [])
    if not isinstance(enfants_in, list):
        raise ValueError("« enfants » doit être une liste")
    enfants: list[dict[str, str]] = []
    for item in enfants_in:
        if not isinstance(item, dict):
            raise ValueError("règle enfant invalide")
        motif = item.get("motif")
        nom = item.get("nom")
        if not isinstance(motif, str) or not motif.strip():
            raise ValueError("« motif » manquant")
        if not isinstance(nom, str) or not nom.strip():
            raise ValueError("« nom » manquant")
        enfants.append({"motif": motif.strip(), "nom": nom.strip()})

    activites_in = data.get("activites", [])
    if not isinstance(activites_in, list):
        raise ValueError("« activites » doit être une liste")
    activites: list[dict[str, str]] = []
    for rule in activites_in:
        if not isinstance(rule, dict):
            raise ValueError("règle invalide")
        motif = rule.get("motif")
        if not isinstance(motif, str) or not motif.strip():
            raise ValueError("« motif » manquant")
        rtype = rule.get("type")
        if rtype not in VALID_RULE_TYPES:
            raise ValueError("« type » invalide")
        item = {"motif": motif.strip(), "type": rtype}
        titre = rule.get("titre")
        if titre is not None:
            if not isinstance(titre, str) or not titre.strip():
                raise ValueError("« titre » invalide")
            item["titre"] = titre.strip()
        activites.append(item)

    prestations_in = data.get("prestations", {})
    if not isinstance(prestations_in, dict):
        raise ValueError("« prestations » doit être un objet")
    prestations: dict[str, str] = {}
    for code, value in prestations_in.items():
        if not str(code).isdigit() or value not in VALID_PRESTATION_VALUES:
            raise ValueError("prestation invalide")
        prestations[str(code)] = value

    return {"enfants": enfants, "exclure": exclure, "activites": activites, "prestations": prestations}


class KiosqueConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._children: dict[str, str] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> KiosqueOptionsFlow:
        return KiosqueOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                children = await self.hass.async_add_executor_job(
                    _probe,
                    user_input[CONF_BASE_URL],
                    user_input[CONF_CODFAM],
                    user_input[CONF_MDP],
                )
            except KiosqueAuthError:
                errors["base"] = "auth_failed"
            except (KiosqueError, OSError):
                errors["base"] = "cannot_connect"
            else:
                if not children:
                    errors["base"] = "no_children"
                else:
                    unique = hashlib.sha256(
                        f"{user_input[CONF_BASE_URL]}|{user_input[CONF_CODFAM]}".encode()
                    ).hexdigest()
                    await self.async_set_unique_id(unique)
                    self._abort_if_unique_id_configured()
                    self._data = user_input
                    self._children = dict(children)
                    return await self.async_step_children()

        schema = vol.Schema({
            vol.Required(CONF_BASE_URL, default=DEFAULT_BASE_URL): str,
            vol.Required(CONF_CODFAM): str,
            vol.Required(CONF_MDP): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_children(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            children = [
                {"id": cid, "name": self._children[cid]} for cid in user_input[CONF_CHILDREN]
            ]
            return self.async_create_entry(
                title="Kiosque Famille",
                data={**self._data, CONF_CHILDREN: children},
                options={CONF_RULES: EMPTY_RULES},
            )

        schema = vol.Schema({
            vol.Required(CONF_CHILDREN): cv.multi_select(self._children),
        })
        return self.async_show_form(step_id="children", data_schema=schema)


class KiosqueOptionsFlow(OptionsFlow):
    """Options : correspondances, et liste des enfants suivis (lue sur le portail)."""

    def __init__(self) -> None:
        self._children: dict[str, str] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["rules", "children"])

    async def async_step_rules(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                rules = parse_rules(user_input[CONF_RULES])
            except ValueError:
                errors["base"] = "invalid_rules"
            else:
                return self.async_create_entry(
                    title="", data={**self.config_entry.options, CONF_RULES: rules}
                )

        current = self.config_entry.options.get(CONF_RULES, EMPTY_RULES)
        schema = vol.Schema({
            vol.Required(
                CONF_RULES,
                default=json.dumps(current, indent=2, ensure_ascii=False),
            ): TextSelector(TextSelectorConfig(multiline=True)),
        })
        return self.async_show_form(step_id="rules", data_schema=schema, errors=errors)

    async def async_step_children(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = [cid for cid in user_input[CONF_CHILDREN] if cid in self._children]
            if not chosen:
                errors["base"] = "no_child_selected"
            else:
                children = [{"id": cid, "name": self._children[cid]} for cid in chosen]
                return self.async_create_entry(
                    title="", data={**self.config_entry.options, CONF_CHILDREN: children}
                )
        else:
            data = self.config_entry.data
            try:
                listed = await self.hass.async_add_executor_job(
                    _probe, data[CONF_BASE_URL], data[CONF_CODFAM], data[CONF_MDP]
                )
            except KiosqueAuthError:
                return self.async_abort(reason="auth_failed")
            except (KiosqueError, OSError):
                return self.async_abort(reason="cannot_connect")
            rules = self.config_entry.options.get(CONF_RULES, EMPTY_RULES)
            self._children = {cid: lab for cid, lab in listed if not excluded_person(lab, rules)}

        current = [c["id"] for c in configured_children(self.config_entry) if c["id"] in self._children]
        schema = vol.Schema({
            vol.Required(CONF_CHILDREN, default=current): cv.multi_select(self._children),
        })
        return self.async_show_form(step_id="children", data_schema=schema, errors=errors)
