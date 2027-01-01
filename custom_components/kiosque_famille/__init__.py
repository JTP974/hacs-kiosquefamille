"""Intégration Kiosque Famille (lecture seule du portail)."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, PLATFORMS, STORAGE_VERSION
from .coordinator import KiosqueCoordinator


async def _async_reload_on_update(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Les correspondances sont enregistrées dans les options : on recharge l'entrée."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    coordinator = KiosqueCoordinator(hass, entry, store)
    await coordinator.async_load()
    # Ne échoue pas si le portail est injoignable : les dernières valeurs restent affichées.
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_start_night_refresh()
    entry.async_on_unload(coordinator.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_update))

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
