import pytest

from shared.validators import MAX_FILENAME_LENGTH, is_valid_filename, sanitize_text


@pytest.mark.parametrize(
    "filename",
    [
        "rapport.txt",
        "console.txt",
        "com10.txt",
        "Résumé été 2026.pdf",
        ".env",
        "a" * MAX_FILENAME_LENGTH,
    ],
)
def test_ordinary_filenames_are_accepted(filename):
    assert is_valid_filename(filename) is True


@pytest.mark.parametrize(
    "filename",
    [
        None,
        42,
        "",
        ".",
        "..",
        "../secret.txt",
        "dossier\\secret.txt",
        "C:secret.txt",
        "question?.txt",
        "fin.",
        "fin ",
        "a" * (MAX_FILENAME_LENGTH + 1),
        "evil\x1b[2K\rrapport.txt",
        "ligne\nsuivante.txt",
        "effacement\x7f.txt",
        "csi\x9b2K.txt",
        "facture\u202efdp.exe",
        "invisible\u200b.txt",
        "NUL",
        "nul.txt",
        "Com1.tar.gz",
        "aux .txt",
    ],
)
def test_dangerous_filenames_are_rejected(filename):
    assert is_valid_filename(filename) is False


def test_sanitize_text_neutralizes_control_characters():
    assert sanitize_text("PC\x1b[2J\r\n\u202eX") == "PC?[2J???X"


def test_sanitize_text_keeps_ordinary_text():
    assert sanitize_text("Réseau local n°2") == "Réseau local n°2"


def test_sanitize_text_limits_length():
    assert sanitize_text("A" * 500, max_length=64) == "A" * 64


@pytest.mark.parametrize("value", [None, 12, ["PC"]])
def test_sanitize_text_replaces_non_text(value):
    assert sanitize_text(value) == "Unknown"
