import hashlib
from types import SimpleNamespace

from server.services.transfer_manager import TransferManager

AGENT_ID = "AGENT_TEST"
SESSION_ID = "SESSION_TEST_001"


def make_request(filename, content, status="Consumed", expected_sha256=None):
    """Construit une demande de transfert pour les tests."""
    return SimpleNamespace(
        request_id=f"REQUEST_{filename}",
        agent_id=AGENT_ID,
        session_id=SESSION_ID,
        filename=filename,
        expected_size=len(content),
        expected_sha256=(
            expected_sha256
            if expected_sha256 is not None
            else hashlib.sha256(content).hexdigest()
        ),
        status=status,
    )


def test_transfer_manager():
    manager = TransferManager()

    # Test 1 : demande non consommée
    content = b"PRAS test content"

    request = make_request(
        "unauthorized.txt",
        content,
        status="Pending",
    )

    try:
        manager.start_upload(request)
        raise AssertionError("Une demande non consommée aurait dû être refusée.")
    except PermissionError:
        print("[OK] Demande non consommée refusée.")

    # Test 2 : nom de fichier dangereux
    request = make_request("../secret.txt", content)

    try:
        manager.start_upload(request)
        raise AssertionError("Un chemin dangereux aurait dû être refusé.")
    except ValueError:
        print("[OK] Chemin de fichier dangereux refusé.")

    # Test 3 : taille excessive
    request = make_request("large.bin", content)
    request.expected_size = 20 * 1024 * 1024

    try:
        manager.start_upload(request)
        raise AssertionError("Une taille excessive aurait dû être refusée.")
    except ValueError:
        print("[OK] Taille excessive refusée.")

    # Test 4 : transfert incomplet
    content = b"PRAS incomplete transfer"

    request = make_request("incomplete.txt", content)
    transfer_id = manager.start_upload(request)

    manager.write_chunk(transfer_id, content[:5])

    try:
        manager.finalize_upload(transfer_id)
        raise AssertionError("Un transfert incomplet aurait dû être refusé.")
    except ValueError:
        print("[OK] Transfert incomplet refusé.")

    assert transfer_id not in manager.active_transfers

    # Test 5 : empreinte SHA-256 incorrecte
    content = b"PRAS hash verification"

    wrong_hash = hashlib.sha256(b"autre contenu").hexdigest()

    request = make_request(
        "wrong_hash.txt",
        content,
        expected_sha256=wrong_hash,
    )

    transfer_id = manager.start_upload(request)
    manager.write_chunk(transfer_id, content)

    try:
        manager.finalize_upload(transfer_id)
        raise AssertionError("Le mauvais SHA-256 aurait dû être refusé.")
    except ValueError:
        print("[OK] Empreinte SHA-256 incorrecte refusée.")

    assert transfer_id not in manager.active_transfers

    # Test 6 : transfert valide
    content = b"PRAS - Test de transfert securise"

    request = make_request("valid.txt", content)
    transfer_id = manager.start_upload(request)

    manager.write_chunk(transfer_id, content)

    result = manager.finalize_upload(transfer_id)

    with open(result["path"], "rb") as file:
        received_content = file.read()

    assert received_content == content
    assert result["request_id"] == request.request_id
    assert result["agent_id"] == AGENT_ID
    assert result["session_id"] == SESSION_ID
    assert result["size"] == len(content)
    assert result["sha256"] == hashlib.sha256(content).hexdigest()

    print("[OK] Transfert valide terminé.")
    print("[OK] Intégrité SHA-256 vérifiée.")
    print("[OK] Demande, agent et session correctement associés.")

    # Nettoyage du fichier produit par le test
    from pathlib import Path

    Path(result["path"]).unlink(missing_ok=True)

    # Test 7 : annulation d'une session
    content = b"PRAS session cancellation"

    request = make_request("session_cancel.txt", content)
    transfer_id = manager.start_upload(request)

    cancelled = manager.abort_session(SESSION_ID)

    assert cancelled == 1
    assert transfer_id not in manager.active_transfers

    print("[OK] Transfert annulé à la fermeture de session.")

    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    test_transfer_manager()
