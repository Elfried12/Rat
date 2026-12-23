from client.modules.file_manager import ClientFileManager


def test_client_file_manager():
    manager = ClientFileManager()

    # Refus sans confirmation
    try:
        manager.prepare_transfer("test.txt", approved=False)
        raise AssertionError("Confirmation obligatoire.")
    except PermissionError:
        print("[OK] Préparation sans confirmation refusée.")

    # Préparation autorisée
    result = manager.prepare_transfer(
        "test.txt",
        approved=True,
    )

    print("[OK] Fichier validé.")
    print("Nom :", result["filename"])
    print("Taille :", result["size"])
    print("SHA-256 :", result["sha256"])

    # Vérification des blocs
    chunks = list(manager.read_chunks("test.txt"))

    assert b"".join(chunks) == open(result["path"], "rb").read()

    print("[OK] Lecture par blocs vérifiée.")
    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    test_client_file_manager()
