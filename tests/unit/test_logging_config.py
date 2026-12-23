import logging
from logging.handlers import RotatingFileHandler

from shared.logging_config import configure_logger


def test_logger_creates_log_file(tmp_path):
    log_file = tmp_path / "test.log"
    logger = configure_logger("TEST_FILE_LOGGER", log_file)

    logger.info("Test de journalisation")

    for handler in logger.handlers:
        handler.flush()

    assert log_file.exists()
    assert "Test de journalisation" in log_file.read_text(encoding="utf-8")


def test_logger_has_file_and_console_handlers(tmp_path):
    log_file = tmp_path / "handlers.log"
    logger = configure_logger("TEST_HANDLERS_LOGGER", log_file)

    assert len(logger.handlers) == 2
    assert any(isinstance(handler, RotatingFileHandler) for handler in logger.handlers)
    assert any(
        isinstance(handler, logging.StreamHandler)
        and not isinstance(handler, RotatingFileHandler)
        for handler in logger.handlers
    )


def test_logger_rotation_configuration(tmp_path):
    log_file = tmp_path / "rotation.log"
    logger = configure_logger("TEST_ROTATION_LOGGER", log_file)

    file_handler = next(
        handler
        for handler in logger.handlers
        if isinstance(handler, RotatingFileHandler)
    )

    assert file_handler.maxBytes == 5 * 1024 * 1024
    assert file_handler.backupCount == 5


def test_logger_does_not_duplicate_handlers(tmp_path):
    log_file = tmp_path / "duplicate.log"

    logger = configure_logger("TEST_DUPLICATE_LOGGER", log_file)
    initial_count = len(logger.handlers)

    configure_logger("TEST_DUPLICATE_LOGGER", log_file)

    assert len(logger.handlers) == initial_count
