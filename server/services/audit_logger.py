from server.config.settings import LOG_FILE
from shared.logging_config import configure_logger


def setup_logger():
    """Configure le logger du serveur PRAS."""
    return configure_logger("PRAS_SERVER", LOG_FILE)


logger = setup_logger()
