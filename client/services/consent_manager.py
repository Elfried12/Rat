"""Consentement local : l'utilisateur du poste a toujours le dernier mot.

Le client conserve sa propre trace des accords et la vérifie avant chaque
opération. Un serveur défaillant ou compromis ne peut donc pas s'en passer.
"""

import time
from dataclasses import dataclass

from shared.protocol import CONSENT_REQUEST_TIMEOUT, PERMISSION_DURATION
from shared.validators import sanitize_text

# Le texte présenté à l'utilisateur est défini ici, jamais par le serveur.
# Une permission sans description est refusée sans être proposée.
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
    # Diagnostic visé, ou None si la permission suffit à définir l'opération.
    operation_id: str | None
    description: str
    reason: str
    expires_at: float


class LocalConsentManager:
    def __init__(self, clock=time.monotonic, diagnostics=None):
        self._clock = clock
        self._diagnostics = diagnostics
        # Les numéros ne sont jamais réutilisés : un numéro resté à l'écran
        # ne peut pas désigner une demande plus récente.
        self._last_number = 0
        self._pending = {}
        self._allowed_until = {}

    def _identify(self, message):
        """Retourne (permission, opération, description) d'une demande valide."""

        permission = message.get("permission")

        if isinstance(permission, str) and permission in PERMISSION_DESCRIPTIONS:
            return permission, None, PERMISSION_DESCRIPTIONS[permission]

        if self._diagnostics is not None and message.get("operation_id") is not None:
            diagnostic, parameters = self._diagnostics.check(
                message["operation_id"], message.get("parameters")
            )

            if diagnostic.permission == permission:
                description = self._diagnostics.describe(diagnostic, parameters)
                return permission, diagnostic.id, description

        raise PermissionError("Unsupported permission.")

    def add_request(self, message):
        """Enregistre une demande du serveur, ou lève une erreur."""

        request_id = message.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("Invalid consent request ID.")

        permission, operation_id, description = self._identify(message)

        if any(
            (request.permission, request.operation_id) == (permission, operation_id)
            for request in self.pending_requests()
        ):
            raise PermissionError("Consent already requested.")

        self._last_number += 1

        request = ConsentRequest(
            number=self._last_number,
            request_id=request_id,
            permission=permission,
            operation_id=operation_id,
            description=description,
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
        self._allowed_until[(request.permission, request.operation_id)] = (
            self._clock() + PERMISSION_DURATION
        )
        return request

    def refuse(self, number):
        return self._take(number)

    def is_allowed(self, permission, operation_id=None):
        end = self._allowed_until.get((permission, operation_id), float("-inf"))
        return self._clock() < end

    def active_permissions(self):
        """Retourne les accords en cours et leur durée restante en secondes.

        Les clés sont des couples (permission, opération).
        """

        now = self._clock()

        return {key: end - now for key, end in self._allowed_until.items() if now < end}

    def revoke(self, permission):
        """Retire une permission, toutes opérations confondues.

        Retourne False si aucun accord n'était actif.
        """

        was_allowed = any(key[0] == permission for key in self.active_permissions())

        self._allowed_until = {
            key: end for key, end in self._allowed_until.items() if key[0] != permission
        }
        return was_allowed

    def clear(self):
        """Oublie demandes et accords : ils ne survivent pas à la session."""

        self._pending.clear()
        self._allowed_until.clear()
