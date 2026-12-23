import hashlib
import hmac
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from server.config.settings import (
    MAX_TRANSFER_SIZE,
    TRANSFER_CHUNK_SIZE,
    TRANSFER_ROOT,
)


@dataclass
class ActiveTransfer:
    transfer_id: str
    request_id: str
    agent_id: str
    session_id: str
    filename: str
    expected_size: int
    expected_sha256: str
    temporary_path: Path
    file: BinaryIO
    received_size: int = 0
    sha256: object = None


class TransferManager:
    """
    Gestionnaire de réception des fichiers autorisés.

    Chaque transfert est lié à une demande consommée,
    à un agent et à une session précise.

    Les fichiers reçus sont stockés exclusivement
    dans TRANSFER_ROOT.
    """

    def __init__(self):
        self.root = Path(TRANSFER_ROOT).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

        self.active_transfers = {}

    @staticmethod
    def validate_agent_id(agent_id):
        return (
            isinstance(agent_id, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", agent_id) is not None
        )

    @staticmethod
    def validate_session_id(session_id):
        return (
            isinstance(session_id, str)
            and 1 <= len(session_id) <= 128
            and not any(ord(char) < 32 for char in session_id)
        )

    @staticmethod
    def validate_filename(filename):
        if not isinstance(filename, str) or not filename:
            return False

        if filename in {".", ".."}:
            return False

        if len(filename) > 180:
            return False

        if Path(filename).name != filename:
            return False

        if "/" in filename or "\\" in filename:
            return False

        if any(ord(char) < 32 for char in filename):
            return False

        if any(char in filename for char in '<>:"|?*'):
            return False

        if filename.endswith((" ", ".")):
            return False

        return True

    @staticmethod
    def validate_sha256(checksum):
        return (
            isinstance(checksum, str)
            and re.fullmatch(r"[a-fA-F0-9]{64}", checksum) is not None
        )

    def _validate_consumed_request(self, request):
        """
        Vérifie que la demande a déjà été approuvée
        par l'opérateur et consommée par le serveur.

        Le serveur doit appeler TransferAuthorization.consume()
        avant de transmettre cette demande au gestionnaire.
        """

        if request is None:
            raise ValueError("Demande de transfert absente.")

        required_fields = (
            "request_id",
            "agent_id",
            "session_id",
            "filename",
            "expected_size",
            "expected_sha256",
            "status",
        )

        for field in required_fields:
            if not hasattr(request, field):
                raise ValueError(f"Champ manquant dans la demande : {field}")

        if request.status != "Consumed":
            raise PermissionError("La demande de transfert n'a pas été consommée.")

        if not isinstance(request.request_id, str) or not request.request_id:
            raise ValueError("Identifiant de demande invalide.")

        if not self.validate_agent_id(request.agent_id):
            raise ValueError("Identifiant agent invalide.")

        if not self.validate_session_id(request.session_id):
            raise ValueError("Identifiant de session invalide.")

        if not self.validate_filename(request.filename):
            raise ValueError("Nom de fichier invalide.")

        if (
            isinstance(request.expected_size, bool)
            or not isinstance(request.expected_size, int)
            or not 0 < request.expected_size <= MAX_TRANSFER_SIZE
        ):
            raise ValueError("Taille de fichier invalide.")

        if not self.validate_sha256(request.expected_sha256):
            raise ValueError("Empreinte SHA-256 invalide.")

    def start_upload(self, request):
        """
        Initialise un transfert à partir d'une demande
        déjà consommée par TransferAuthorization.
        """

        self._validate_consumed_request(request)

        # Une demande ne peut pas démarrer deux transferts.
        for transfer in self.active_transfers.values():
            if transfer.request_id == request.request_id:
                raise ValueError("Cette demande possède déjà un transfert actif.")

        agent_dir = self.root / request.agent_id

        agent_dir.mkdir(parents=True, exist_ok=True)

        resolved_agent_dir = agent_dir.resolve()

        if resolved_agent_dir.parent != self.root:
            raise ValueError("Répertoire de destination invalide.")

        transfer_id = uuid.uuid4().hex

        temporary_path = resolved_agent_dir / f"{transfer_id}.part"

        file_handle = temporary_path.open("xb")

        transfer = ActiveTransfer(
            transfer_id=transfer_id,
            request_id=request.request_id,
            agent_id=request.agent_id,
            session_id=request.session_id,
            filename=request.filename,
            expected_size=request.expected_size,
            expected_sha256=request.expected_sha256.lower(),
            temporary_path=temporary_path,
            file=file_handle,
            sha256=hashlib.sha256(),
        )

        self.active_transfers[transfer_id] = transfer

        return transfer_id

    def write_chunk(self, transfer_id, chunk):
        """
        Enregistre un bloc de données.

        Les blocs sont limités à TRANSFER_CHUNK_SIZE.
        Tout dépassement entraîne l'annulation du transfert.
        """

        transfer = self.active_transfers.get(transfer_id)

        if transfer is None:
            raise ValueError("Transfert inconnu.")

        if not isinstance(chunk, bytes) or not chunk:
            raise ValueError("Bloc de données invalide.")

        if len(chunk) > TRANSFER_CHUNK_SIZE:
            self.abort_upload(transfer_id)
            raise ValueError("Bloc de données trop volumineux.")

        new_size = transfer.received_size + len(chunk)

        if new_size > transfer.expected_size:
            self.abort_upload(transfer_id)
            raise ValueError("Taille reçue supérieure à la taille prévue.")

        try:
            transfer.file.write(chunk)
            transfer.sha256.update(chunk)
            transfer.received_size = new_size

        except Exception:
            self.abort_upload(transfer_id)
            raise

    def finalize_upload(self, transfer_id):
        """
        Termine le transfert uniquement si :

        - La taille reçue correspond à la taille autorisée.
        - Le SHA-256 correspond à celui de la demande initiale.
        """

        transfer = self.active_transfers.get(transfer_id)

        if transfer is None:
            raise ValueError("Transfert inconnu.")

        if transfer.received_size != transfer.expected_size:
            self.abort_upload(transfer_id)
            raise ValueError("Transfert incomplet.")

        actual_hash = transfer.sha256.hexdigest()

        if not hmac.compare_digest(
            actual_hash,
            transfer.expected_sha256,
        ):
            self.abort_upload(transfer_id)
            raise ValueError("Échec de vérification SHA-256.")

        final_path = (
            transfer.temporary_path.parent
            / f"{transfer.transfer_id}_{transfer.filename}"
        )

        try:
            transfer.file.flush()
            os.fsync(transfer.file.fileno())
            transfer.file.close()

            resolved_final_path = final_path.resolve()

            if resolved_final_path.parent != transfer.temporary_path.parent:
                raise ValueError("Destination finale invalide.")

            transfer.temporary_path.replace(resolved_final_path)

            result = {
                "transfer_id": transfer.transfer_id,
                "request_id": transfer.request_id,
                "agent_id": transfer.agent_id,
                "session_id": transfer.session_id,
                "filename": transfer.filename,
                "size": transfer.received_size,
                "sha256": actual_hash,
                "path": str(resolved_final_path),
            }

            return result

        except Exception:
            self.abort_upload(transfer_id)
            raise

        finally:
            self.active_transfers.pop(transfer_id, None)

    def abort_upload(self, transfer_id):
        """
        Annule un transfert et supprime son fichier temporaire.
        """

        transfer = self.active_transfers.pop(
            transfer_id,
            None,
        )

        if transfer is None:
            return False

        try:
            if not transfer.file.closed:
                transfer.file.close()

        finally:
            transfer.temporary_path.unlink(missing_ok=True)

        return True

    def abort_session(self, session_id):
        """
        Annule tous les transferts associés à une session.
        """

        transfer_ids = [
            transfer_id
            for transfer_id, transfer in self.active_transfers.items()
            if transfer.session_id == session_id
        ]

        for transfer_id in transfer_ids:
            self.abort_upload(transfer_id)

        return len(transfer_ids)

    def abort_all(self):
        """
        Annule tous les transferts actifs.
        """

        for transfer_id in list(self.active_transfers):
            self.abort_upload(transfer_id)
