import hashlib

import pytest

from client.modules.file_receiver import FileReceiver, ReceptionError
from client.services.consent_manager import LocalConsentManager

CONTENT = b"contenu de test PRAS"
MAX_SIZE = 1024


@pytest.fixture
def receiver(tmp_path):
    return FileReceiver(tmp_path / "received", MAX_SIZE)


def describe_file(filename="rapport.txt", content=CONTENT, **overrides):
    return {
        "filename": filename,
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        **overrides,
    }


def begin(receiver, transfer_id="T1", **parameters):
    receiver.begin(receiver.parse_offer(transfer_id, describe_file(**parameters)))


def files(receiver):
    return sorted(path.name for path in receiver.root.iterdir())


def test_complete_file_is_saved(receiver):
    begin(receiver)
    receiver.write("T1", CONTENT[:5])
    receiver.write("T1", CONTENT[5:])

    path = receiver.complete("T1")

    assert path == receiver.root / "rapport.txt"
    assert path.read_bytes() == CONTENT
    assert files(receiver) == ["rapport.txt"]


def test_existing_files_are_never_overwritten(receiver):
    (receiver.root / "rapport.txt").write_bytes(b"original")
    (receiver.root / "rapport (1).txt").write_bytes(b"autre")

    begin(receiver)
    receiver.write("T1", CONTENT)

    assert receiver.complete("T1").name == "rapport (2).txt"
    assert (receiver.root / "rapport.txt").read_bytes() == b"original"


@pytest.mark.parametrize("sent", [CONTENT[:-1], CONTENT[:-1] + b"X"])
def test_incomplete_or_altered_file_is_deleted(receiver, sent):
    begin(receiver)
    receiver.write("T1", sent)

    with pytest.raises(ReceptionError) as error:
        receiver.complete("T1")

    assert error.value.code == "integrity_failed"
    assert files(receiver) == []


def test_too_much_data_stops_the_reception(receiver):
    begin(receiver)

    with pytest.raises(ReceptionError):
        receiver.write("T1", CONTENT + b"X")

    assert files(receiver) == []


@pytest.mark.parametrize("transfer_id", ["T2", None, ["T1"]])
def test_other_transfer_cannot_write(receiver, transfer_id):
    begin(receiver)

    with pytest.raises(ReceptionError):
        receiver.write(transfer_id, CONTENT)

    # Le transfert légitime n'est pas perturbé.
    receiver.write("T1", CONTENT)
    assert receiver.complete("T1").exists()


def test_abort_deletes_the_partial_file(receiver):
    begin(receiver)
    receiver.write("T1", CONTENT[:5])

    assert receiver.abort("T2") is None
    assert receiver.abort("T1").filename == "rapport.txt"
    assert receiver.abort() is None
    assert files(receiver) == []


def test_leftovers_are_removed_at_startup(receiver):
    (receiver.root / ".pras-abandon.part").write_bytes(b"x")
    (receiver.root / "garde.part").write_bytes(b"x")

    FileReceiver(receiver.root, MAX_SIZE)

    assert files(receiver) == ["garde.part"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"filename": "../secret.txt"},
        {"filename": "C:\\Windows\\x.txt"},
        {"filename": "nul.txt"},
        {"size": 0},
        {"size": MAX_SIZE + 1},
        {"size": True},
        {"sha256": "z" * 64},
        {"sha256": None},
        {"option": 1},
    ],
)
def test_invalid_offer_is_rejected(receiver, overrides):
    with pytest.raises(ValueError):
        receiver.parse_offer("T1", describe_file() | overrides)


@pytest.mark.parametrize("transfer_id", ["../x", "", None, "a" * 65])
def test_invalid_transfer_id_is_rejected(receiver, transfer_id):
    with pytest.raises(ValueError):
        receiver.parse_offer(transfer_id, describe_file())


@pytest.mark.parametrize(
    ("filename", "warned"),
    [("outil.exe", True), ("facture.pdf.PS1", True), ("photo.png", False)],
)
def test_executable_files_are_accepted_with_a_warning(receiver, filename, warned):
    offer = receiver.parse_offer("T1", describe_file(filename=filename))

    assert ("ATTENTION" in receiver.describe(offer)) is warned


def test_acceptance_covers_a_single_file(receiver):
    consents = LocalConsentManager(receiver=receiver)
    request = consents.add_request(
        {
            "request_id": "REQ_1",
            "permission": "transfer.server_to_client",
            "operation_id": "T1",
            "parameters": describe_file(),
        }
    )
    consents.accept(request.number)

    assert receiver.active_offer.transfer_id == "T1"
    assert consents.active_permissions() == {}
