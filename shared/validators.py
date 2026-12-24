"""Règles de validation communes au client et au serveur PRAS."""

import ipaddress
import re

from shared.protocol import MAX_TRANSFER_FILENAME_LENGTH

MAX_FILENAME_LENGTH = MAX_TRANSFER_FILENAME_LENGTH

# Séparateurs de chemin et caractères interdits par Windows.
FORBIDDEN_FILENAME_CHARACTERS = frozenset('/\\<>:"|?*')

# Noms de périphériques Windows, réservés quelle que soit l'extension :
# écrire dans "nul.txt" n'écrit dans aucun fichier.
RESERVED_FILENAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
    + [f"{device}{digit}" for device in ("COM", "LPT") for digit in "123456789¹²³"]
)


def is_valid_filename(filename: object) -> bool:
    """Indique si un nom de fichier est simple, borné et affichable sans risque.

    `isprintable()` écarte les séquences de contrôle du terminal, mais aussi les
    caractères Unicode invisibles ou qui inversent le sens de lecture : ils
    permettraient de montrer à l'opérateur un autre nom que le nom réel.
    """

    return (
        isinstance(filename, str)
        and 0 < len(filename) <= MAX_FILENAME_LENGTH
        and filename.isprintable()
        and FORBIDDEN_FILENAME_CHARACTERS.isdisjoint(filename)
        # Couvre aussi "." et "..".
        and not filename.endswith((" ", "."))
        and filename.split(".")[0].rstrip().upper() not in RESERVED_FILENAMES
    )


def sanitize_text(value: object, max_length: int = 128) -> str:
    """Rend un texte reçu d'un agent affichable et le limite en taille.

    Une information descriptive ne justifie pas de refuser la connexion : les
    caractères non affichables sont remplacés par "?" plutôt que rejetés.
    """

    if not isinstance(value, str):
        return "Unknown"

    return "".join(
        character if character.isprintable() else "?"
        for character in value[:max_length]
    )


def sanitize_output(value: object, max_length: int) -> str:
    """Comme `sanitize_text`, mais conserve les retours à la ligne."""

    if not isinstance(value, str):
        return "Unknown"

    return "\n".join(
        sanitize_text(line, max_length)
        for line in value[:max_length].expandtabs(4).splitlines()
    )


def normalize_destination(destination: object) -> str:
    """Normalise une adresse IP ou un nom de machine, ou lève ValueError.

    Un nom ne peut pas commencer par "-" : transmis à un programme, il pourrait
    sinon être pris pour une option.
    """

    if not isinstance(destination, str) or not 0 < len(destination) <= 253:
        raise ValueError("Destination invalide.")

    if "%" not in destination:
        try:
            return str(ipaddress.ip_address(destination))
        except ValueError:
            pass

    label = r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"

    if not re.fullmatch(rf"{label}(\.{label})*", destination):
        raise ValueError("Destination invalide.")

    return destination.lower()
