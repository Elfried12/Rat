"""Règles de validation communes au client et au serveur PRAS."""

from shared.protocol import MAX_TRANSFER_FILENAME_LENGTH

MAX_FILENAME_LENGTH = MAX_TRANSFER_FILENAME_LENGTH

# Séparateurs de chemin et caractères interdits par Windows.
FORBIDDEN_FILENAME_CHARACTERS = frozenset('/\\<>:"|?*')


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
