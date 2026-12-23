import hashlib

from server.services.transfer_authorization import (
    TransferAuthorization,
)


def test_transfer_authorization():
    manager = TransferAuthorization(validity_seconds=120)

    agent_id = "AGENT_001"
    session_id = "SESSION_001"
    filename = "document.txt"
    content = b"Document de test PRAS"
    expected_size = len(content)
    expected_sha256 = hashlib.sha256(content).hexdigest()

    # 1. Création d'une demande
    request = manager.create_request(
        agent_id=agent_id,
        session_id=session_id,
        filename=filename,
        expected_size=expected_size,
        expected_sha256=expected_sha256,
    )

    assert request.status == "Pending"
    assert request.expected_sha256 == expected_sha256
    print("[OK] Demande créée avec SHA-256 et session.")

    # 2. Approbation implicite interdite
    try:
        manager.approve(request.request_id)
        raise AssertionError("Approbation implicite acceptée.")
    except PermissionError:
        print("[OK] Approbation implicite refusée.")

    # 3. Approbation explicite
    manager.approve(
        request.request_id,
        operator_confirmed=True,
    )

    assert request.status == "Approved"
    print("[OK] Approbation opérateur validée.")

    confirmation = {
        "request_id": request.request_id,
        "agent_id": agent_id,
        "session_id": session_id,
        "filename": filename,
        "expected_size": expected_size,
        "expected_sha256": expected_sha256,
    }

    # 4. Confirmation absente
    try:
        manager.consume(**confirmation)
        raise AssertionError("Confirmation absente acceptée.")
    except PermissionError:
        print("[OK] Confirmation absente refusée.")

    # 5. Mauvaise session
    try:
        manager.consume(
            **{
                **confirmation,
                "session_id": "SESSION_002",
                "client_confirmed": True,
            }
        )
        raise AssertionError("Mauvaise session acceptée.")
    except PermissionError:
        print("[OK] Mauvaise session refusée.")

    # 6. Mauvais nom
    try:
        manager.consume(
            **{
                **confirmation,
                "filename": "autre.txt",
                "client_confirmed": True,
            }
        )
        raise AssertionError("Mauvais nom accepté.")
    except PermissionError:
        print("[OK] Mauvais nom refusé.")

    # 7. Mauvaise taille
    try:
        manager.consume(
            **{
                **confirmation,
                "expected_size": expected_size + 1,
                "client_confirmed": True,
            }
        )
        raise AssertionError("Mauvaise taille acceptée.")
    except PermissionError:
        print("[OK] Mauvaise taille refusée.")

    # 8. Mauvaise empreinte
    try:
        manager.consume(
            **{
                **confirmation,
                "expected_sha256": hashlib.sha256(b"autre contenu").hexdigest(),
                "client_confirmed": True,
            }
        )
        raise AssertionError("Mauvais SHA-256 accepté.")
    except PermissionError:
        print("[OK] Mauvais SHA-256 refusé.")

    # 9. Consommation valide
    manager.consume(
        **confirmation,
        client_confirmed=True,
    )

    assert request.status == "Consumed"
    print("[OK] Autorisation consommée.")

    # 10. Réutilisation interdite
    try:
        manager.consume(
            **confirmation,
            client_confirmed=True,
        )
        raise AssertionError("Réutilisation acceptée.")
    except PermissionError:
        print("[OK] Réutilisation refusée.")

    # 11. Refus explicite par l'opérateur
    denied_request = manager.create_request(
        agent_id="AGENT_002",
        session_id="SESSION_002",
        filename="refused.txt",
        expected_size=10,
        expected_sha256=hashlib.sha256(b"0123456789").hexdigest(),
    )

    try:
        manager.deny(denied_request.request_id)
        raise AssertionError("Refus implicite accepté.")
    except PermissionError:
        print("[OK] Refus sans confirmation interdit.")

    manager.deny(
        denied_request.request_id,
        operator_confirmed=True,
    )

    assert denied_request.status == "Denied"
    print("[OK] Refus explicite validé.")

    # 12. Empreintes SHA-256 invalides
    invalid_hashes = [
        "",
        "12345",
        "z" * 64,
        None,
    ]

    for invalid_hash in invalid_hashes:
        try:
            manager.create_request(
                agent_id="AGENT_003",
                session_id="SESSION_003",
                filename="invalid.txt",
                expected_size=100,
                expected_sha256=invalid_hash,
            )
            raise AssertionError("Empreinte invalide acceptée.")
        except ValueError:
            pass

    print("[OK] Empreintes SHA-256 invalides refusées.")

    # 13. Annulation d'une demande Pending
    pending_request = manager.create_request(
        agent_id="AGENT_004",
        session_id="SESSION_004",
        filename="pending.txt",
        expected_size=10,
        expected_sha256=hashlib.sha256(b"0123456789").hexdigest(),
    )

    manager.cancel(
        pending_request.request_id,
        "AGENT_004",
        "SESSION_004",
    )

    assert pending_request.status == "Cancelled"
    print("[OK] Demande Pending annulée.")

    # 14. Annulation d'une demande Approved
    approved_request = manager.create_request(
        agent_id="AGENT_005",
        session_id="SESSION_005",
        filename="approved.txt",
        expected_size=10,
        expected_sha256=hashlib.sha256(b"0123456789").hexdigest(),
    )

    manager.approve(
        approved_request.request_id,
        operator_confirmed=True,
    )

    manager.cancel(
        approved_request.request_id,
        "AGENT_005",
        "SESSION_005",
    )

    assert approved_request.status == "Cancelled"
    print("[OK] Demande Approved annulée.")

    # 15. Mauvaise session : annulation interdite
    protected_request = manager.create_request(
        agent_id="AGENT_006",
        session_id="SESSION_006",
        filename="protected.txt",
        expected_size=10,
        expected_sha256=hashlib.sha256(b"0123456789").hexdigest(),
    )

    try:
        manager.cancel(
            protected_request.request_id,
            "AGENT_006",
            "SESSION_WRONG",
        )
        raise AssertionError("Annulation depuis une mauvaise session acceptée.")
    except PermissionError:
        print("[OK] Annulation depuis une mauvaise session refusée.")

    assert protected_request.status == "Pending"

    # 16. Demande consommée : annulation interdite
    consumed_request = manager.create_request(
        agent_id="AGENT_007",
        session_id="SESSION_007",
        filename="consumed.txt",
        expected_size=10,
        expected_sha256=hashlib.sha256(b"0123456789").hexdigest(),
    )

    manager.approve(
        consumed_request.request_id,
        operator_confirmed=True,
    )

    manager.consume(
        request_id=consumed_request.request_id,
        agent_id="AGENT_007",
        session_id="SESSION_007",
        filename="consumed.txt",
        expected_size=10,
        expected_sha256=hashlib.sha256(b"0123456789").hexdigest(),
        client_confirmed=True,
    )

    try:
        manager.cancel(
            consumed_request.request_id,
            "AGENT_007",
            "SESSION_007",
        )
        raise AssertionError("Demande consommée annulée.")
    except ValueError:
        print("[OK] Annulation après consommation refusée.")

    assert consumed_request.status == "Consumed"

    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    test_transfer_authorization()
