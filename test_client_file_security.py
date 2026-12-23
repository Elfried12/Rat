from client.modules.file_manager import ClientFileManager


def expect_error(label, function, expected_exception):
    try:
        function()
        raise AssertionError(f"{label} : refus attendu.")
    except expected_exception:
        print(f"[OK] {label}")


def test_client_file_security():
    manager = ClientFileManager()

    # 1. Refuser les chemins externes
    expect_error(
        "Chemin externe refusé",
        lambda: manager.prepare_transfer(
            "../secret.txt",
            approved=True,
        ),
        ValueError,
    )

    # 2. Refuser les chemins absolus
    expect_error(
        "Chemin absolu refusé",
        lambda: manager.prepare_transfer(
            str(manager.root / "test.txt"),
            approved=True,
        ),
        ValueError,
    )

    # 3. Refuser un fichier inexistant
    expect_error(
        "Fichier inexistant refusé",
        lambda: manager.prepare_transfer(
            "inexistant.txt",
            approved=True,
        ),
        FileNotFoundError,
    )

    # 4. Refuser une taille excessive
    large_file = manager.root / "large_test.bin"

    try:
        with large_file.open("wb") as file:
            file.truncate(11 * 1024 * 1024)

        expect_error(
            "Fichier dépassant 10 Mo refusé",
            lambda: manager.prepare_transfer(
                "large_test.bin",
                approved=True,
            ),
            ValueError,
        )
    finally:
        large_file.unlink(missing_ok=True)

    print("\nTous les tests de sécurité sont réussis.")


if __name__ == "__main__":
    test_client_file_security()
