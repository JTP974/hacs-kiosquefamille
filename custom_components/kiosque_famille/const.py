"""Constantes de l'intégration Kiosque Famille."""

DOMAIN = "kiosque_famille"
PLATFORMS = ["calendar", "sensor"]

STORAGE_VERSION = 1

CONF_BASE_URL = "base_url"
CONF_CODFAM = "codfam"
CONF_MDP = "mdp"
CONF_CHILDREN = "children"
CONF_RULES = "correspondances"

DEFAULT_BASE_URL = "https://pierrelaye.kiosquefamille.fr/kiosque"

# Interrogation nocturne (heure locale)
NIGHT_HOUR = 3
NIGHT_MINUTE = 15

# Types d'activité reconnus, et valeur pour ignorer une activité ou une prestation
KINDS = ("mercredi", "hiver", "noel", "cantine")
IGNORE = "ignorer"
VALID_RULE_TYPES = set(KINDS) | {IGNORE}
VALID_PRESTATION_VALUES = {"journée", "demi-journée", IGNORE}

# Prestations connues (à confirmer sur le portail)
# 6768 / 6769 : mercredi journée / demi-journée (confirmé)
# 7125 / 7123 : vacances d'hiver journée / demi-journée (hypothèse)
FULL_DAY_PRESTATIONS = {"6768", "7125"}
HALF_DAY_PRESTATIONS = {"6769", "7123"}
KNOWN_PRESTATIONS = {
    "mercredi": {"6768", "6769"},
    "hiver": {"7123", "7125"},
    "noel": {"7103", "7105"},
}
# Prestations du mercredi sans rapport avec le calendrier (repas, pointages, absences)
KNOWN_IGNORED_PRESTATIONS = {
    "mercredi": {"6764", "6765", "6766", "6767", "6776", "4452", "4456"},
}

EMPTY_RULES = {"enfants": [], "exclure": [], "activites": [], "prestations": {}}


def configured_children(entry) -> list[dict[str, str]]:
    """Enfants suivis : ceux choisis dans les options, sinon ceux de la configuration initiale."""
    return entry.options.get(CONF_CHILDREN, entry.data.get(CONF_CHILDREN, []))


def excluded_person(label: str, rules) -> bool:
    """Vrai si le libellé d'une personne du portail figure dans « exclure » (ex. un parent)."""
    low = label.casefold()
    return any(str(m).strip() and str(m).strip().casefold() in low for m in rules.get("exclure", []))
