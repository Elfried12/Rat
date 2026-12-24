"""Consentement local : l'utilisateur du poste a toujours le dernier mot.

Le client conserve sa propre trace des accords et la vérifie avant chaque
opération. Un serveur défaillant ou compromis ne peut donc pas s'en passer.
"""

import re
import time
from dataclasses import dataclass

from client.modules.file_receiver import FileOffer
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


FILE_RECEPTION = "transfer.server_to_client"
FILE_SEARCH = "files.search"
SECURITY_AUDIT = "security.audit"
SCREEN_CAPTURE = "screen.capture"
CAMERA_SNAPSHOT = "camera.snapshot"

# Une seule demande à la fois, et un accord qui ne sert qu'une fois.
SINGLE_USE_PERMISSIONS = frozenset(
    {FILE_RECEPTION, SECURITY_AUDIT, SCREEN_CAPTURE, CAMERA_SNAPSHOT}
)

# Opérations sans paramètre, décrites par un texte fixe.
ONE_SHOT_DESCRIPTIONS = {
    SECURITY_AUDIT: (
        "Contrôler la sécurité de ce poste : pare-feu, antivirus, mises à jour, UAC, "
        "Bureau à distance et chiffrement du disque. Le rapport sera conservé sur le "
        "serveur. Aucun réglage n'est modifié ; aucun compte ni mot de passe n'est lu."
    ),
    CAMERA_SNAPSHOT: (
        "/!\\ ACTIVER LA CAMÉRA pour prendre une seule photo. Vous verrez la photo "
        "et déciderez ensuite de l'envoyer ou de la supprimer. Une photo envoyée "
        "est conservée sur le serveur."
    ),
    SCREEN_CAPTURE: (
        "Capturer une fois l'écran principal. Vous verrez l'image et déciderez "
        "ensuite de l'envoyer ou de la supprimer. Une image envoyée est conservée "
        "sur le serveur."
    ),
}


@dataclass(frozen=True)
class ConsentRequest:
    number: int
    request_id: str
    permission: str
    # Diagnostic ou transfert visé, ou None si la permission suffit.
    operation_id: str | None
    description: str
    reason: str
    expires_at: float
    # Fichier proposé, pour une demande de réception.
    offer: FileOffer | None = None

    @property
    def single_use(self):
        return self.permission in SINGLE_USE_PERMISSIONS


class LocalConsentManager:
    def __init__(
        self, clock=time.monotonic, diagnostics=None, receiver=None, searcher=None
    ):
        self._clock = clock
        self._diagnostics = diagnostics
        self._receiver = receiver
        self._searcher = searcher
        # Les numéros ne sont jamais réutilisés : un numéro resté à l'écran
        # ne peut pas désigner une demande plus récente.
        self._last_number = 0
        self._pending = {}
        self._allowed_until = {}

    def _identify(self, message):
        """Retourne les champs qui définissent une demande valide."""

        permission = message.get("permission")

        if isinstance(permission, str) and permission in PERMISSION_DESCRIPTIONS:
            return {
                "permission": permission,
                "operation_id": None,
                "description": PERMISSION_DESCRIPTIONS[permission],
            }

        if isinstance(permission, str) and permission in ONE_SHOT_DESCRIPTIONS:
            operation_id = message.get("operation_id")

            if not isinstance(operation_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{1,64}", operation_id
            ):
                raise ValueError("Invalid operation ID.")

            return {
                "permission": permission,
                "operation_id": operation_id,
                "description": ONE_SHOT_DESCRIPTIONS[permission],
            }

        if self._searcher is not None and permission == FILE_SEARCH:
            criteria = self._searcher.check(message.get("parameters"))
            return {
                "permission": permission,
                "operation_id": None,
                "description": self._searcher.describe(criteria),
            }

        if self._receiver is not None and permission == FILE_RECEPTION:
            if self._receiver.active_offer:
                raise PermissionError("A file reception is already active.")

            offer = self._receiver.parse_offer(
                message.get("operation_id"), message.get("parameters")
            )
            return {
                "permission": permission,
                "operation_id": offer.transfer_id,
                "description": self._receiver.describe(offer),
                "offer": offer,
            }

        if self._diagnostics is not None and message.get("operation_id") is not None:
            diagnostic, parameters = self._diagnostics.check(
                message["operation_id"], message.get("parameters")
            )

            if diagnostic.permission == permission:
                return {
                    "permission": permission,
                    "operation_id": diagnostic.id,
                    "description": self._diagnostics.describe(diagnostic, parameters),
                }

        raise PermissionError("Unsupported permission.")

    def add_request(self, message):
        """Enregistre une demande du serveur, ou lève une erreur."""

        request_id = message.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("Invalid consent request ID.")

        details = self._identify(message)

        if any(
            request.permission == details["permission"]
            and (request.operation_id == details["operation_id"] or request.single_use)
            for request in self.pending_requests()
        ):
            raise PermissionError("Consent already requested.")

        self._last_number += 1

        request = ConsentRequest(
            number=self._last_number,
            request_id=request_id,
            reason=sanitize_text(message.get("reason"), max_length=200),
            expires_at=self._clock() + CONSENT_REQUEST_TIMEOUT,
            **details,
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

        # Accord à usage unique : c'est le FileReceiver qui le porte, pour ce
        # seul fichier. Aucun accord durable n'est enregistré.
        if request.offer is not None:
            self._receiver.begin(request.offer)
            return request

        self._allowed_until[(request.permission, request.operation_id)] = (
            self._clock() + PERMISSION_DURATION
        )
        return request

    def refuse(self, number):
        return self._take(number)

    def is_allowed(self, permission, operation_id=None):
        end = self._allowed_until.get((permission, operation_id), float("-inf"))
        return self._clock() < end

    def consume(self, permission, operation_id):
        """Retire l'accord d'une opération exécutée s'il est à usage unique."""

        if permission in SINGLE_USE_PERMISSIONS:
            self._allowed_until.pop((permission, operation_id), None)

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

    def discard(self, operation_id):
        """Retire une demande annulée par l'opérateur."""

        for number, request in list(self._pending.items()):
            if request.operation_id == operation_id:
                del self._pending[number]
                return request

        return None

    def clear(self):
        """Oublie demandes et accords : ils ne survivent pas à la session."""

        self._pending.clear()
        self._allowed_until.clear()
