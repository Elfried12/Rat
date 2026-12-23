from unittest.mock import patch

from server.interface.command_handler import CommandHandler
from server.services.transfer_authorization import TransferAuthorization


class FakeServer:
    def __init__(self):
        self.transfer_authorization = TransferAuthorization()


def main():
    server = FakeServer()
    handler = CommandHandler(server)
    manager = server.transfer_authorization

    # Création de deux demandes fictives
    approval_request = manager.create_request("AGENT_001", "rapport.txt", 1024)

    denial_request = manager.create_request("AGENT_002", "document.pdf", 2048)

    print("\n========== TEST COMMAND HANDLER ==========")

    # Test 1 : afficher les demandes
    handler.execute("requests")

    print("[OK] Consultation des demandes.")

    # Test 2 : approuver une demande
    with patch("builtins.input", return_value="oui"):
        handler.execute(f"approve {approval_request.request_id}")

    assert approval_request.status == "Approved"
    print("[OK] Approbation confirmée.")

    # Test 3 : refuser une demande
    with patch("builtins.input", return_value="oui"):
        handler.execute(f"deny {denial_request.request_id}")

    assert denial_request.status == "Denied"
    print("[OK] Refus confirmé.")

    # Test 4 : annuler une approbation
    cancelled_request = manager.create_request("AGENT_001", "annulation.txt", 512)

    with patch("builtins.input", return_value="non"):
        handler.execute(f"approve {cancelled_request.request_id}")

    assert cancelled_request.status == "Pending"
    print("[OK] Annulation sans modification du statut.")

    # Test 5 : vérifier qu'une demande traitée ne peut pas être réutilisée
    with patch("builtins.input", return_value="oui"):
        handler.execute(f"deny {approval_request.request_id}")

    assert approval_request.status == "Approved"
    print("[OK] Réutilisation d'une demande traitée refusée.")

    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    main()
