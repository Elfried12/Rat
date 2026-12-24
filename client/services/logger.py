from client.config.settings import CLIENT_LOG_FILE
from shared.logging_config import configure_logger


def setup_logger():
    """Configure le logger du client PRAS."""
    return configure_logger("PRAS_CLIENT", CLIENT_LOG_FILE)


logger = setup_logger()


def display(*args, **kwargs):
    """Affiche un message destiné à l'utilisateur et le trace (debug).

    Sépare la présentation (sortie standard de la console interactive) de
    la journalisation : chaque ligne montrée reste disponible dans les
    journaux au niveau debug.
    """

    print(*args, **kwargs)

    if args:
        separator = kwargs.get("sep", " ")
        logger.debug("console | %s", separator.join(str(a) for a in args))
