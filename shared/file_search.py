"""Critères de recherche de fichiers, communs au client et au serveur."""

import re
import shlex
from datetime import date

from shared.validators import FORBIDDEN_FILENAME_CHARACTERS

MAX_SEARCH_RESULTS = 50
MAX_NAME_LENGTH = 100
MAX_SIZE = 2**50

SEARCH_USAGE = (
    "search [nom=texte] [ext=pdf] [min=10ko] [max=5mo] "
    "[apres=AAAA-MM-JJ] [avant=AAAA-MM-JJ]"
)

# Mot-clé de la console -> critère du protocole.
KEYWORDS = {
    "nom": "name",
    "ext": "extension",
    "min": "min_size",
    "max": "max_size",
    "apres": "modified_after",
    "après": "modified_after",
    "avant": "modified_before",
}

SIZE_UNITS = {"": 1, "o": 1, "ko": 1024, "mo": 1024**2, "go": 1024**3}


def _validate_name(value):
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= MAX_NAME_LENGTH
        or not value.isprintable()
        or not FORBIDDEN_FILENAME_CHARACTERS.isdisjoint(value)
    ):
        raise ValueError("Nom invalide : texte simple attendu, sans * ni chemin.")

    return value


def _validate_extension(value):
    if not isinstance(value, str) or not re.fullmatch(r"\.?[A-Za-z0-9]{1,10}", value):
        raise ValueError("Extension invalide, par exemple : ext=pdf")

    return value.removeprefix(".").lower()


def _validate_size(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= MAX_SIZE
    ):
        raise ValueError("Taille invalide, par exemple : min=10ko")

    return value


def _validate_date(value):
    # Le format est vérifié d'abord : fromisoformat accepte d'autres écritures.
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            parsed = None

        # Hors de ces bornes, Windows ne sait pas convertir une date locale.
        if parsed is not None and 1980 <= parsed.year <= 2100:
            return parsed.isoformat()

    raise ValueError("Date invalide, format attendu : AAAA-MM-JJ, depuis 1980")


VALIDATORS = {
    "name": _validate_name,
    "extension": _validate_extension,
    "min_size": _validate_size,
    "max_size": _validate_size,
    "modified_after": _validate_date,
    "modified_before": _validate_date,
}


def validate_criteria(criteria: object) -> dict:
    """Retourne les critères normalisés, ou lève ValueError.

    Au moins un critère est exigé : la recherche ne sert pas à dresser
    l'inventaire complet d'un poste.
    """

    if (
        not isinstance(criteria, dict)
        or not criteria
        or not criteria.keys() <= (VALIDATORS.keys())
    ):
        raise ValueError(f"Usage : {SEARCH_USAGE}")

    result = {key: VALIDATORS[key](value) for key, value in criteria.items()}

    if result.get("min_size", 0) > result.get("max_size", MAX_SIZE):
        raise ValueError("La taille minimale dépasse la taille maximale.")

    if result.get("modified_after", "") >= result.get("modified_before", "9999-99-99"):
        raise ValueError("La période est vide : apres doit précéder avant.")

    return result


def _parse_size(text):
    match = re.fullmatch(r"([0-9]{1,15})([a-z]*)", text.lower())

    if match is None or match[2] not in SIZE_UNITS:
        raise ValueError("Taille invalide, par exemple : min=10ko")

    return int(match[1]) * SIZE_UNITS[match[2]]


def parse_search(text: str) -> dict:
    """Convertit la saisie de l'opérateur en critères validés."""

    try:
        words = shlex.split(text)
    except ValueError as error:
        raise ValueError('Guillemets manquants, par exemple : nom="l\'été"') from error

    criteria = {}

    for word in words:
        keyword, separator, value = word.partition("=")
        key = KEYWORDS.get(keyword.lower()) if separator else None

        if key is None or key in criteria:
            raise ValueError(f"Usage : {SEARCH_USAGE}")

        criteria[key] = _parse_size(value) if key.endswith("_size") else value

    return validate_criteria(criteria)


def describe_criteria(criteria: dict) -> str:
    """Forme lisible de critères validés."""

    labels = {
        "name": "nom contenant « {} »",
        "extension": "extension .{}",
        "min_size": "au moins {} octets",
        "max_size": "au plus {} octets",
        "modified_after": "modifié depuis le {}",
        "modified_before": "modifié avant le {}",
    }

    return ", ".join(
        label.format(criteria[key]) for key, label in labels.items() if key in criteria
    )
