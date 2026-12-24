import re
import time
import uuid
from dataclasses import dataclass

from server.services.audit_logger import logger
from shared.validators import sanitize_text

# Liste blanche des capacités autorisées dans PRAS.
# Une capacité absente de cette liste est systématiquement refusée.
ALLOWED_PERMISSIONS = frozenset(
    {
        "system.read",
        "network.read",
        "diagnostics.ping",
        "diagnostics.command",
        "transfer.client_to_server",
        "transfer.server_to_client",
        "files.search",
        "security.audit",
        "input.simulation",
        "screen.capture",
        "camera.snapshot",
        "camera.stream",
        "audio.record",
    }
)

# Capacités sensibles : chaque octroi vise une seule opération et disparaît
# à la première utilisation. Un ancien accord ne peut donc rien redéclencher.
SINGLE_USE_PERMISSIONS = frozenset(
    {
        "transfer.client_to_server",
        "transfer.server_to_client",
        "security.audit",
        "screen.capture",
        "camera.snapshot",
        "camera.stream",
        "audio.record",
    }
)

MAX_PERMISSION_DURATION = 24 * 60 * 60


@dataclass(frozen=True)
class PermissionGrant:
    """Représente une permission accordée à une session précise.

    `granted_at` et `expires_at` sont des instants monotones : ils servent à
    mesurer une durée et ne correspondent pas à une date.
    """

    grant_id: str
    agent_id: str
    session_id: str
    permission: str
    operation_id: str | None
    granted_at: float
    expires_at: float

    @property
    def single_use(self) -> bool:
        return self.permission in SINGLE_USE_PERMISSIONS


class PermissionManager:
    """Gère les autorisations temporaires des agents PRAS.

    Avant d'exécuter une opération, appeler `authorize()`. `check()` ne fait
    que consulter l'état et ne consomme pas les octrois à usage unique.
    """

    def __init__(self, clock=time.monotonic):
        # Horloge monotone : modifier l'heure du système ne prolonge
        # et n'abrège aucun octroi.
        self._grants = {}
        self._clock = clock

    @staticmethod
    def _validate_identity(agent_id, session_id):
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("Invalid agent ID.")

        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("Invalid session ID.")

    @staticmethod
    def _is_known(permission):
        return isinstance(permission, str) and permission in ALLOWED_PERMISSIONS

    @staticmethod
    def _validate_operation(permission, operation_id):
        if operation_id is None:
            if permission in SINGLE_USE_PERMISSIONS:
                raise ValueError("Operation ID required for this permission.")
            return

        if not isinstance(operation_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,64}", operation_id
        ):
            raise ValueError("Invalid operation ID.")

    @staticmethod
    def _log_denial(agent_id, session_id, permission, reason):
        logger.warning(
            "Permission denied: agent=%s session=%s permission=%s reason=%s",
            sanitize_text(agent_id),
            sanitize_text(session_id),
            sanitize_text(permission),
            reason,
        )

    @staticmethod
    def _log_grant(event, grant):
        logger.info(
            "Permission %s: id=%s agent=%s session=%s permission=%s operation=%s",
            event,
            grant.grant_id,
            grant.agent_id,
            grant.session_id,
            grant.permission,
            grant.operation_id or "-",
        )

    def _remove(self, grant, event):
        del self._grants[grant.grant_id]
        self._log_grant(event, grant)

    def _find(self, agent_id, session_id, permission, operation_id):
        """Retourne l'octroi valide correspondant exactement à l'opération."""

        self.cleanup_expired()

        wanted = (agent_id, session_id, permission, operation_id)

        for grant in self._grants.values():
            if wanted == (
                grant.agent_id,
                grant.session_id,
                grant.permission,
                grant.operation_id,
            ):
                return grant

        return None

    def grant(
        self,
        agent_id,
        session_id,
        permission,
        duration_seconds=300,
        operator_confirmed=False,
        client_confirmed=False,
        operation_id=None,
    ):
        """Accorde une permission après double confirmation.

        Un nouvel octroi remplace celui qui visait la même opération.
        """

        self._validate_identity(agent_id, session_id)

        if not self._is_known(permission):
            self._log_denial(agent_id, session_id, permission, "unknown permission")
            raise PermissionError("Permission is not allowed.")

        if operator_confirmed is not True:
            self._log_denial(agent_id, session_id, permission, "no operator approval")
            raise PermissionError("Operator confirmation required.")

        if client_confirmed is not True:
            self._log_denial(agent_id, session_id, permission, "no local consent")
            raise PermissionError("Client confirmation required.")

        self._validate_operation(permission, operation_id)

        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, (int, float))
            or not 0 < duration_seconds <= MAX_PERMISSION_DURATION
        ):
            raise ValueError("Invalid permission duration.")

        previous = self._find(agent_id, session_id, permission, operation_id)

        if previous is not None:
            self._remove(previous, "replaced")

        now = self._clock()

        grant = PermissionGrant(
            grant_id=uuid.uuid4().hex,
            agent_id=agent_id,
            session_id=session_id,
            permission=permission,
            operation_id=operation_id,
            granted_at=now,
            expires_at=now + duration_seconds,
        )

        self._grants[grant.grant_id] = grant
        self._log_grant("granted", grant)

        return grant

    def check(self, agent_id, session_id, permission, operation_id=None):
        """Indique si l'opération est autorisée, sans consommer l'octroi."""

        self._validate_identity(agent_id, session_id)

        return (
            self._is_known(permission)
            and self._find(agent_id, session_id, permission, operation_id) is not None
        )

    def authorize(self, agent_id, session_id, permission, operation_id=None):
        """Décide si l'opération peut s'exécuter maintenant.

        La décision est journalisée et consomme un octroi à usage unique.
        """

        self._validate_identity(agent_id, session_id)

        if not self._is_known(permission):
            self._log_denial(agent_id, session_id, permission, "unknown permission")
            return False

        grant = self._find(agent_id, session_id, permission, operation_id)

        if grant is None:
            self._log_denial(agent_id, session_id, permission, "no active grant")
            return False

        if grant.single_use:
            self._remove(grant, "consumed")
        else:
            self._log_grant("used", grant)

        return True

    def list_active(self):
        """Retourne les octrois encore valides, du plus ancien au plus récent."""

        self.cleanup_expired()

        return list(self._grants.values())

    def remaining_seconds(self, grant):
        """Retourne la durée de validité restante d'un octroi."""

        return max(0, grant.expires_at - self._clock())

    def revoke_grant(self, grant_id):
        """Révoque un octroi par son identifiant et le retourne s'il existait."""

        self.cleanup_expired()

        grant = self._grants.get(grant_id) if isinstance(grant_id, str) else None

        if grant is not None:
            self._remove(grant, "revoked")

        return grant

    def revoke(self, agent_id, session_id, permission):
        """Révoque une permission d'une session, toutes opérations confondues."""

        self._validate_identity(agent_id, session_id)

        if not self._is_known(permission):
            raise PermissionError("Permission is not allowed.")

        revoked = [
            grant
            for grant in self.list_active()
            if (grant.agent_id, grant.session_id, grant.permission)
            == (agent_id, session_id, permission)
        ]

        for grant in revoked:
            self._remove(grant, "revoked")

        return bool(revoked)

    def revoke_session(self, agent_id, session_id):
        """Révoque toutes les permissions d'une session précise."""

        self._validate_identity(agent_id, session_id)

        revoked = [
            grant
            for grant in self.list_active()
            if (grant.agent_id, grant.session_id) == (agent_id, session_id)
        ]

        for grant in revoked:
            self._remove(grant, "revoked with session")

        return len(revoked)

    def cleanup_expired(self):
        """Supprime toutes les permissions expirées."""

        now = self._clock()
        expired = [grant for grant in self._grants.values() if now >= grant.expires_at]

        for grant in expired:
            self._remove(grant, "expired")

        return len(expired)
