import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from server.config.settings import MAX_TRANSFER_SIZE


@dataclass
class TransferRequest:
    request_id: str
    agent_id: str
    session_id: str
    filename: str
    expected_size: int
    expected_sha256: str
    created_at: datetime
    expires_at: datetime
    status: str = "Pending"


class TransferAuthorization:
    """
    Gestion locale des autorisations de transfert.

    Un transfert nécessite :
    1. Une demande créée par le client.
    2. Une approbation explicite de l'opérateur.
    3. Une confirmation explicite du client.
    4. Une session authentifiée correspondant à la demande.

    Une demande consommée peut également échouer
    si l'initialisation du transfert rencontre un problème.
    """

    def __init__(self, validity_seconds=120):
        self.requests = {}
        self.validity_seconds = validity_seconds

    @staticmethod
    def _now():
        return datetime.now(UTC)

    def create_request(
        self,
        agent_id,
        session_id,
        filename,
        expected_size,
        expected_sha256,
    ):
        if not isinstance(agent_id, str) or not agent_id:
            raise ValueError("Identifiant agent invalide.")

        if not isinstance(session_id, str) or not session_id:
            raise ValueError("Identifiant de session invalide.")

        if not isinstance(filename, str) or not filename:
            raise ValueError("Nom de fichier invalide.")

        if "/" in filename or "\\" in filename or filename in {".", ".."}:
            raise ValueError("Nom de fichier non autorisé.")

        if isinstance(expected_size, bool) or not isinstance(expected_size, int):
            raise ValueError("Taille invalide.")

        if not 0 < expected_size <= MAX_TRANSFER_SIZE:
            raise ValueError("Taille maximale dépassée.")

        if not isinstance(expected_sha256, str) or not re.fullmatch(
            r"[a-fA-F0-9]{64}", expected_sha256
        ):
            raise ValueError("Empreinte SHA-256 invalide.")

        now = self._now()

        request = TransferRequest(
            request_id=uuid.uuid4().hex,
            agent_id=agent_id,
            session_id=session_id,
            filename=filename,
            expected_size=expected_size,
            expected_sha256=expected_sha256.lower(),
            created_at=now,
            expires_at=now + timedelta(seconds=self.validity_seconds),
        )

        self.requests[request.request_id] = request

        return request

    def approve(self, request_id, operator_confirmed=False):
        request = self.get_request(request_id)

        if request is None:
            raise ValueError("Demande inconnue.")

        if request.status != "Pending":
            raise ValueError("Demande non disponible.")

        if self._now() >= request.expires_at:
            request.status = "Expired"
            raise TimeoutError("Demande expirée.")

        if operator_confirmed is not True:
            raise PermissionError("Approbation refusée.")

        request.status = "Approved"
        return True

    def consume(
        self,
        request_id,
        agent_id,
        session_id,
        filename,
        expected_size,
        expected_sha256,
        client_confirmed=False,
    ):
        request = self.get_request(request_id)

        if request is None:
            raise ValueError("Demande inconnue.")

        if request.status != "Approved":
            raise PermissionError("Demande non approuvée.")

        if self._now() >= request.expires_at:
            request.status = "Expired"
            raise TimeoutError("Demande expirée.")

        if client_confirmed is not True:
            raise PermissionError("Confirmation du client obligatoire.")

        if not isinstance(expected_sha256, str):
            raise ValueError("Empreinte SHA-256 invalide.")

        if isinstance(expected_size, bool) or not isinstance(expected_size, int):
            raise ValueError("Taille invalide.")

        if not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256):
            raise ValueError("Empreinte SHA-256 invalide.")

        if (
            request.agent_id != agent_id
            or request.session_id != session_id
            or request.filename != filename
            or request.expected_size != expected_size
            or request.expected_sha256 != expected_sha256.lower()
        ):
            raise PermissionError(
                "Les paramètres de confirmation ne correspondent pas."
            )

        request.status = "Consumed"
        return True

    def fail(self, request_id, agent_id, session_id):
        """
        Marque comme échouée une demande déjà consommée.

        Cette opération est réservée à l'agent et à la session
        à l'origine de la demande.

        Une demande échouée ne peut pas être réutilisée.
        """

        request = self.get_request(request_id)

        if request is None:
            raise ValueError("Demande inconnue.")

        if request.agent_id != agent_id or request.session_id != session_id:
            raise PermissionError("Cette demande appartient à une autre session.")

        if request.status != "Consumed":
            raise ValueError("Seule une demande consommée peut échouer.")

        request.status = "Failed"
        return True

    def deny(self, request_id, operator_confirmed=False):
        request = self.get_request(request_id)

        if request is None:
            raise ValueError("Demande inconnue.")

        if request.status != "Pending":
            raise ValueError("Cette demande ne peut plus être refusée.")

        if self._now() >= request.expires_at:
            request.status = "Expired"
            raise TimeoutError("Demande expirée.")

        if operator_confirmed is not True:
            raise PermissionError("Refus non confirmé par l'opérateur.")

        request.status = "Denied"
        return True

    def cancel(self, request_id, agent_id, session_id):
        """
        Annule une demande Pending ou Approved.

        Seul le client à l'origine de la demande,
        depuis la même session, peut l'annuler.
        """

        request = self.get_request(request_id)

        if request is None:
            raise ValueError("Demande inconnue.")

        if request.agent_id != agent_id or request.session_id != session_id:
            raise PermissionError("Cette demande appartient à une autre session.")

        if request.status not in {"Pending", "Approved"}:
            raise ValueError("Cette demande ne peut plus être annulée.")

        if self._now() >= request.expires_at:
            request.status = "Expired"
            raise TimeoutError("Demande expirée.")

        request.status = "Cancelled"
        return True

    def get_request(self, request_id):
        if not isinstance(request_id, str):
            return None

        return self.requests.get(request_id)

    def cleanup_expired(self):
        now = self._now()

        for request in self.requests.values():
            if request.status in {"Pending", "Approved"} and now >= request.expires_at:
                request.status = "Expired"
