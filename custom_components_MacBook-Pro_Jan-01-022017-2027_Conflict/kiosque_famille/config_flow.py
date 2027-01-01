"""Configuration : identifiants du portail, puis choix des enfants dans la liste du portail."""
from __future__ import annotations

import hashlib
import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import config_validation as cv

from .api import KiosqueAuthError, KiosqueClient, KiosqueError
from .const import CONF_BASE_URL, CONF_CHILDREN, CONF_CODFAM, CONF_MDP, DEFAULT_BASE_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)


def _probe(base_url: str, codfam: str, mdp: str) -> list[tuple[str, str]]:
    """Connexion puis liste des enfants du sélecteur. Session fermée dans tous les cas."""
    client = KiosqueClient(base_url, codfam, mdp)
    try:
        client.login()
        return client.list_children()
    finally:
        client.logout()


class KiosqueConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._children: dict[str, str] = {}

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
            vol.Required(CONF_MDP): str,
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
            )

        schema = vol.Schema({
            vol.Required(CONF_CHILDREN): cv.multi_select(self._children),
        })
        return self.async_show_form(step_id="children", data_schema=schema)
