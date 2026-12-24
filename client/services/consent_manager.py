"""Consentement local : l'utilisateur du poste a toujours le dernier mot.

Le client conserve sa propre trace des accords et la vérifie avant chaque
opération. Un serveur défaillant ou compromis ne peut donc pas s'en passer.
"""

import time
from dataclasses import dataclass

from shared.protocol import CONSENT_REQUEST_TIMEOUT, PERMISSION_DURATION
from shared.validators import sanitize_text

# Le texte présenté à l'utilisateur est défini ici, jamais par le serveur.
# Une permission absente de cette liste est refusée sans être proposée.
PERMISSION_DESCRIPTIONS = {
    "network.read": (
        "Lire la configuration réseau : interfaces, adresses IP et MAC, "
        "compteurs de trafic."
    ),
}


@dataclass(frozen=True)
class ConsentRequest:
    number: int
    request_id: str
    permission: str
    reason: str
    expires_at: float


class LocalConsentManager:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        # Les numéros ne sont jamais réutilisés : un numéro resté à l'écran
        # ne peut pas désigner une demande plus récente.
        self._last_number = 0
        self._pending = {}
        self._allowed_until = {}

    def add_request(self, message):
        """Enregistre une demande du serveur, ou lève une erreur."""

        request_id = message.get("request_id")
        permission = message.get("permission")

        if not isinstance(request_id, str) or not request_id:
            raise ValueError("Invalid consent request ID.")

        if not isinstance(permission, str) or permission not in PERMISSION_DESCRIPTIONS:
            raise PermissionError("Unsupported permission.")

        if any(request.permission == permission for request in self.pending_requests()):
            raise PermissionError("Consent already requested.")

        self._last_number += 1

        request = ConsentRequest(
            number=self._last_number,
            request_id=request_id,
            permission=permission,
            reason=sanitize_text(message.get("reason"), max_length=200),
            expires_at=self._clock() + CONSENT_REQUEST_TIMEOUT,
        )
        self._pending[request.number] = request

        return request

    def pending_requests(self):
        now = self._clock()

        self._pending = {
            number: request
            for number, request in self._pending.items()
            if now < request.expires_at
        }
        return list(self._pending.values())

    def _take(self, number):
        self.pending_requests()
        request = self._pending.pop(number, None)

        if request is None:
            raise ValueError("Demande inconnue ou expirée.")

        return request

    def accept(self, number):
        request = self._take(number)
        self._allowed_until[request.permission] = self._clock() + PERMISSION_DURATION
        return request

    def refuse(self, number):
        return self._take(number)

    def is_allowed(self, permission):
        return self._clock() < self._allowed_until.get(permission, float("-inf"))

    def active_permissions(self):
        """Retourne les accords en cours et leur durée restante en secondes."""

        now = self._clock()

        return {
            permission: end - now
            for permission, end in self._allowed_until.items()
            if now < end
        }

    def revoke(self, permission):
        """Retire un accord. Retourne False s'il n'était plus actif."""

        was_allowed = self.is_allowed(permission)
        self._allowed_until.pop(permission, None)
        return was_allowed

    def clear(self):
        """Oublie demandes et accords : ils ne survivent pas à la session."""

        self._pending.clear()
        self._allowed_until.clear()
