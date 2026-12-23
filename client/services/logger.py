from client.config.settings import CLIENT_LOG_FILE
from shared.logging_config import configure_logger


def setup_logger():
    """Configure le logger du client PRAS."""
    return configure_logger("PRAS_CLIENT", CLIENT_LOG_FILE)


logger = setup_logger()
