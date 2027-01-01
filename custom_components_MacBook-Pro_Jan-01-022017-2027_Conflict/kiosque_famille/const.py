"""Constantes de l'intégration Kiosque Famille."""

DOMAIN = "kiosque_famille"
PLATFORMS = ["calendar", "sensor"]

STORAGE_VERSION = 1

CONF_BASE_URL = "base_url"
CONF_CODFAM = "codfam"
CONF_MDP = "mdp"
CONF_CHILDREN = "children"

DEFAULT_BASE_URL = "https://pierrelaye.kiosquefamille.fr/kiosque"

# Interrogation nocturne (heure locale)
NIGHT_HOUR = 3
NIGHT_MINUTE = 15

# Prestations : à confirmer sur le portail.
# 6768 / 6769 : mercredi (journée / demi-journée), confirmé.
# 7125 / 7123 : vacances d'hiver (journée / demi-journée), hypothèse à confirmer.
FULL_DAY_PRESTATIONS = {"6768", "7125"}
HALF_DAY_PRESTATIONS = {"6769", "7123"}

# Seules ces prestations du mercredi alimentent le calendrier
# (les autres : repas, pointages, absences, dépassement).
MERCREDI_PRESTATIONS = {"6768", "6769"}
