from unittest.mock import patch

from client.modules.file_manager import ClientFileManager


def main():
    manager = ClientFileManager()

    print("========== CLIENT CONSENT TEST ==========")

    # Refus local
    with patch("builtins.input", return_value="non"):
        try:
            manager.confirm_and_prepare_transfer("test.txt")
        except PermissionError:
            print("[OK] Refus local respecté.")
        else:
            raise AssertionError("Le refus aurait dû être appliqué.")

    # Acceptation locale
    with patch("builtins.input", return_value="oui"):
        try:
            result = manager.confirm_and_prepare_transfer("test.txt")
            assert result["filename"] == "test.txt"
            assert len(result["sha256"]) == 64
            print("[OK] Confirmation locale validée.")
        except FileNotFoundError:
            print("[INFO] Place test.txt dans storage/client_transfers pour ce test.")

    print("=========================================")


if __name__ == "__main__":
    main()
