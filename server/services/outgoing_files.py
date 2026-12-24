"""Fichiers que l'opérateur peut proposer aux agents."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from shared.validators import is_valid_filename


@dataclass(frozen=True)
class OutgoingFile:
    """Contenu figé en mémoire.

    L'empreinte présentée à l'utilisateur est celle des octets envoyés, même si
    le fichier change sur le disque pendant qu'il réfléchit.
    """

    name: str
    content: bytes
    sha256: str

    @property
    def size(self):
        return len(self.content)


class OutgoingFileManager:
    def __init__(self, root, max_size):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._max_size = max_size

    def _is_regular(self, path):
        # Un lien pourrait faire sortir un fichier extérieur au dossier.
        return path.is_file() and not path.is_symlink() and not path.is_junction()

    def list_files(self):
        """Retourne les couples (nom, taille) des fichiers proposables."""

        return sorted(
            (path.name, path.stat().st_size)
            for path in self.root.iterdir()
            if is_valid_filename(path.name)
            and self._is_regular(path)
            and not path.name.startswith(".")
        )

    def load(self, filename):
        """Charge un fichier du dossier d'envoi, ou lève ValueError."""

        if not is_valid_filename(filename):
            raise ValueError("Nom de fichier non autorisé.")

        path = self.root / filename

        if not self._is_regular(path):
            raise ValueError(f"Fichier introuvable dans {self.root} : {filename}")

        # Un octet de plus que la limite suffit à détecter un dépassement.
        with path.open("rb") as file:
            content = file.read(self._max_size + 1)

        if not 0 < len(content) <= self._max_size:
            raise ValueError(
                f"Fichier vide ou supérieur à {self._max_size // 1024**2} Mo."
            )

        return OutgoingFile(filename, content, hashlib.sha256(content).hexdigest())
