"""Réception des fichiers envoyés par l'opérateur, après accord local.

PRAS enregistre le fichier et s'arrête là : il ne l'ouvre et ne l'exécute jamais.
"""

import hashlib
import hmac
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from shared.protocol import (
    ERROR_INTEGRITY,
    ERROR_OPERATION_FAILED,
    ERROR_TRANSFER_CANCELLED,
)
from shared.validators import is_valid_filename

TEMPORARY_PREFIX = ".pras-"

# Extensions qui peuvent exécuter du code à l'ouverture. Elles déclenchent un
# avertissement, pas un refus : la décision revient à l'utilisateur.
EXECUTABLE_EXTENSIONS = frozenset(
    """
    .appx .bat .cmd .com .cpl .dll .docm .exe .hta .jar .js .jse .lnk .msi .msix
    .msp .pif .ps1 .psm1 .py .pyw .reg .scr .sh .vbe .vbs .wsf .wsh .xlsm
    """.split()
)


class ReceptionError(Exception):
    """Échec de réception ; `code` est transmis au serveur."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class FileOffer:
    transfer_id: str
    filename: str
    size: int
    sha256: str


@dataclass
class _Reception:
    offer: FileOffer
    path: Path
    file: BinaryIO
    digest: object
    received: int = 0


class FileReceiver:
    def __init__(self, root, max_size):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._max_size = max_size
        self._reception = None
        self._remove_leftovers()

    def _remove_leftovers(self):
        """Supprime les fichiers partiels laissés par un arrêt brutal."""

        for path in self.root.glob(f"{TEMPORARY_PREFIX}*.part"):
            try:
                path.unlink()
            except OSError:
                # Encore utilisé par un autre client de ce poste.
                continue

    @property
    def active_offer(self):
        return self._reception.offer if self._reception else None

    def parse_offer(self, transfer_id, parameters):
        """Valide une proposition de fichier, ou lève ValueError."""

        if not isinstance(transfer_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,64}", transfer_id
        ):
            raise ValueError("Identifiant de transfert invalide.")

        if not isinstance(parameters, dict) or set(parameters) != {
            "filename",
            "size",
            "sha256",
        }:
            raise ValueError("Description de fichier invalide.")

        size = parameters["size"]
        sha256 = parameters["sha256"]

        if not is_valid_filename(parameters["filename"]):
            raise ValueError("Nom de fichier non autorisé.")

        if (
            isinstance(size, bool)
            or not isinstance(size, int)
            or not 0 < size <= self._max_size
        ):
            raise ValueError("Taille de fichier invalide.")

        if not isinstance(sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", sha256):
            raise ValueError("Empreinte SHA-256 invalide.")

        return FileOffer(transfer_id, parameters["filename"], size, sha256)

    def describe(self, offer):
        """Texte de consentement présenté à l'utilisateur."""

        text = (
            f"Recevoir le fichier « {offer.filename} » ({offer.size} octets) "
            f"dans {self.root}. Il ne sera ni ouvert ni exécuté par PRAS. "
            f"SHA-256 : {offer.sha256}."
        )

        if Path(offer.filename).suffix.lower() in EXECUTABLE_EXTENSIONS:
            text += (
                "\n/!\\ ATTENTION : ce type de fichier peut exécuter du code. "
                "N'acceptez que si vous l'attendiez."
            )

        return text

    def begin(self, offer):
        """Ouvre la réception d'un fichier que l'utilisateur vient d'accepter."""

        if self._reception is not None:
            raise ValueError("Une réception est déjà en cours.")

        # Nom temporaire choisi ici : rien du serveur n'entre dans ce chemin.
        path = self.root / f"{TEMPORARY_PREFIX}{uuid.uuid4().hex}.part"

        self._reception = _Reception(offer, path, path.open("xb"), hashlib.sha256())

    def _get(self, transfer_id):
        if self._reception is None or self._reception.offer.transfer_id != transfer_id:
            raise ReceptionError(
                ERROR_TRANSFER_CANCELLED, "Aucune réception active pour ce transfert."
            )

        return self._reception

    def write(self, transfer_id, chunk):
        reception = self._get(transfer_id)

        if reception.received + len(chunk) > reception.offer.size:
            self.abort()
            raise ReceptionError(ERROR_INTEGRITY, "Taille annoncée dépassée.")

        try:
            reception.file.write(chunk)
        except OSError as error:
            self.abort()
            raise ReceptionError(ERROR_OPERATION_FAILED, str(error)) from error

        reception.digest.update(chunk)
        reception.received += len(chunk)

    def complete(self, transfer_id):
        """Vérifie le fichier et lui donne son nom définitif."""

        reception = self._get(transfer_id)
        offer = reception.offer

        if reception.received != offer.size or not hmac.compare_digest(
            reception.digest.hexdigest(), offer.sha256
        ):
            self.abort()
            raise ReceptionError(ERROR_INTEGRITY, "Taille ou empreinte incorrecte.")

        try:
            reception.file.close()
            destination = self._available_path(offer.filename)
            reception.path.rename(destination)
        except OSError as error:
            self.abort()
            raise ReceptionError(ERROR_OPERATION_FAILED, str(error)) from error

        self._reception = None
        return destination

    def _available_path(self, filename):
        """Évite d'écraser un fichier existant : "a.txt" devient "a (1).txt"."""

        path = self.root / filename
        number = 0

        while path.exists() or path.is_symlink():
            number += 1
            original = Path(filename)
            path = self.root / f"{original.stem} ({number}){original.suffix}"

        return path

    def abort(self, transfer_id=None):
        """Abandonne la réception en cours et supprime le fichier partiel.

        Avec `transfer_id`, n'agit que sur ce transfert. Retourne l'offre
        abandonnée, ou None.
        """

        offer = self.active_offer

        if offer is None or transfer_id not in (None, offer.transfer_id):
            return None

        reception, self._reception = self._reception, None

        try:
            reception.file.close()
        except OSError:
            # Disque plein : le tampon n'a pas pu être écrit.
            pass

        reception.path.unlink(missing_ok=True)
        return offer
