import hashlib
from pathlib import Path

from client.config.settings import (
    CLIENT_TRANSFER_ROOT,
    MAX_TRANSFER_SIZE,
    TRANSFER_CHUNK_SIZE,
)
from client.services.logger import display


class ClientFileManager:
    """Gestion locale et contrôlée des fichiers à transférer."""

    def __init__(self):
        self.root = Path(CLIENT_TRANSFER_ROOT).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def validate_file(self, filename):
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError("Nom de fichier invalide.")

        candidate = Path(filename)

        if (
            candidate.is_absolute()
            or len(candidate.parts) != 1
            or candidate.name in {".", ".."}
        ):
            raise ValueError("Chemin non autorisé.")

        original_path = self.root / candidate.name

        if original_path.is_symlink():
            raise ValueError("Les liens symboliques sont interdits.")

        source = original_path.resolve(strict=True)

        if source.parent != self.root:
            raise ValueError("Fichier hors du répertoire autorisé.")

        if not source.is_file():
            raise ValueError("Le chemin ne désigne pas un fichier régulier.")

        size = source.stat().st_size

        if not 0 < size <= MAX_TRANSFER_SIZE:
            raise ValueError("Taille invalide ou limite maximale dépassée.")

        return source, size

    def calculate_sha256(self, source):
        digest = hashlib.sha256()

        with source.open("rb") as file:
            while True:
                chunk = file.read(TRANSFER_CHUNK_SIZE)

                if not chunk:
                    break

                digest.update(chunk)

        return digest.hexdigest()

    def prepare_transfer(self, filename, approved=False):
        if approved is not True:
            raise PermissionError("Confirmation locale obligatoire.")

        source, size = self.validate_file(filename)
        checksum = self.calculate_sha256(source)

        return {
            "filename": source.name,
            "size": size,
            "sha256": checksum,
            "path": str(source),
        }

    def confirm_and_prepare_transfer(self, filename):
        source, size = self.validate_file(filename)
        checksum = self.calculate_sha256(source)

        display("\n========== TRANSFER CONFIRMATION ==========")
        display(f"File       : {source.name}")
        display(f"Size       : {size} bytes")
        display(f"SHA-256    : {checksum}")
        display("===========================================")

        confirmation = (
            input("Autoriser le transfert de ce fichier ? (oui/non) : ").strip().lower()
        )

        if confirmation != "oui":
            raise PermissionError("Transfert refusé localement.")

        current_source, current_size = self.validate_file(filename)
        current_checksum = self.calculate_sha256(current_source)

        if (
            current_size != size
            or current_checksum != checksum
            or current_source != source
        ):
            raise RuntimeError("Le fichier a changé après la confirmation.")

        return {
            "filename": source.name,
            "size": size,
            "sha256": checksum,
            "path": str(source),
        }

    def read_chunks(self, filename, expected_sha256=None):
        """
        Lit le fichier par blocs et vérifie son intégrité
        pendant toute la lecture.
        """

        source, expected_size = self.validate_file(filename)

        if expected_sha256 is not None:
            if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
                raise ValueError("Empreinte SHA-256 invalide.")

        digest = hashlib.sha256()
        total_read = 0

        with source.open("rb") as file:
            while True:
                chunk = file.read(TRANSFER_CHUNK_SIZE)

                if not chunk:
                    break

                total_read += len(chunk)

                if total_read > expected_size:
                    raise RuntimeError("Le fichier a changé pendant sa lecture.")

                digest.update(chunk)
                yield chunk

        if total_read != expected_size:
            raise RuntimeError("La taille du fichier a changé pendant sa lecture.")

        actual_hash = digest.hexdigest()

        if (
            expected_sha256 is not None
            and actual_hash.lower() != expected_sha256.lower()
        ):
            raise RuntimeError("Le SHA-256 du fichier a changé depuis sa confirmation.")
