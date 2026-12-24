import hashlib

import pytest

from server.services.outgoing_files import OutgoingFileManager


@pytest.fixture
def outgoing(tmp_path):
    manager = OutgoingFileManager(tmp_path / "outgoing", max_size=100)
    (manager.root / "rapport final.txt").write_bytes(b"PRAS")
    return manager


def test_file_is_loaded_with_its_hash(outgoing):
    file = outgoing.load("rapport final.txt")

    assert (file.content, file.size) == (b"PRAS", 4)
    assert file.sha256 == hashlib.sha256(b"PRAS").hexdigest()


def test_only_regular_visible_files_are_listed(outgoing):
    (outgoing.root / ".gitkeep").touch()
    (outgoing.root / "dossier").mkdir()

    assert outgoing.list_files() == [("rapport final.txt", 4)]


@pytest.mark.parametrize(
    "filename", ["absent.txt", "../secret.txt", "dossier", "", "vide.txt", "gros.bin"]
)
def test_invalid_file_is_refused(outgoing, filename):
    (outgoing.root.parent / "secret.txt").write_bytes(b"secret")
    (outgoing.root / "dossier").mkdir()
    (outgoing.root / "vide.txt").touch()
    (outgoing.root / "gros.bin").write_bytes(b"x" * 101)

    with pytest.raises(ValueError):
        outgoing.load(filename)


def test_symbolic_link_is_refused(outgoing):
    secret = outgoing.root.parent / "secret.txt"
    secret.write_bytes(b"secret")

    try:
        (outgoing.root / "lien.txt").symlink_to(secret)
    except OSError:
        pytest.skip("Windows exige un privilège pour créer un lien symbolique.")

    with pytest.raises(ValueError):
        outgoing.load("lien.txt")

    assert outgoing.list_files() == [("rapport final.txt", 4)]
