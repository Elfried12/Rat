import time
from dataclasses import dataclass

from server.services.audit_logger import logger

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

MAX_PERMISSION_DURATION = 24 * 60 * 60


@dataclass
class PermissionGrant:
    """Représente une permission accordée à une session précise."""

    agent_id: str
    session_id: str
    permission: str
    granted_at: float
    expires_at: float


class PermissionManager:
    """Gère les autorisations temporaires des agents PRAS."""

    def __init__(self, clock=time.time):
        self._grants = {}
        self._clock = clock

    @staticmethod
    def _validate_identity(agent_id, session_id):
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("Invalid agent ID.")

        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("Invalid session ID.")

    @staticmethod
    def _validate_permission(permission):
        if not isinstance(permission, str) or permission not in ALLOWED_PERMISSIONS:
            raise PermissionError("Permission is not allowed.")

    def grant(
        self,
        agent_id,
        session_id,
        permission,
        duration_seconds=300,
        operator_confirmed=False,
        client_confirmed=False,
    ):
        """Accorde une permission après double confirmation."""

        self._validate_identity(agent_id, session_id)
        self._validate_permission(permission)

        if operator_confirmed is not True:
            raise PermissionError("Operator confirmation required.")

        if client_confirmed is not True:
            raise PermissionError("Client confirmation required.")

        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, (int, float))
            or not 0 < duration_seconds <= MAX_PERMISSION_DURATION
        ):
            raise ValueError("Invalid permission duration.")

        now = self._clock()
        key = (agent_id, session_id, permission)

        grant = PermissionGrant(
            agent_id=agent_id,
            session_id=session_id,
            permission=permission,
            granted_at=now,
            expires_at=now + duration_seconds,
        )

        self._grants[key] = grant

        logger.info(
            "Permission granted: agent=%s session=%s permission=%s",
            agent_id,
            session_id,
            permission,
        )

        return grant

    def check(self, agent_id, session_id, permission):
        """Vérifie si une session possède une permission encore valide."""

        self._validate_identity(agent_id, session_id)
        self._validate_permission(permission)

        key = (agent_id, session_id, permission)
        grant = self._grants.get(key)

        if grant is None:
            logger.warning(
                "Permission denied: agent=%s session=%s permission=%s",
                agent_id,
                session_id,
                permission,
            )
            return False

        if self._clock() >= grant.expires_at:
            del self._grants[key]

            logger.info(
                "Permission expired: agent=%s session=%s permission=%s",
                agent_id,
                session_id,
                permission,
            )
            return False

        return True

    def revoke(self, agent_id, session_id, permission):
        """Révoque une permission appartenant à une session précise."""

        self._validate_identity(agent_id, session_id)
        self._validate_permission(permission)

        key = (agent_id, session_id, permission)
        grant = self._grants.pop(key, None)

        if grant is None:
            return False

        logger.info(
            "Permission revoked: agent=%s session=%s permission=%s",
            agent_id,
            session_id,
            permission,
        )

        return True

    def revoke_session(self, agent_id, session_id):
        """Révoque toutes les permissions d'une session précise."""

        self._validate_identity(agent_id, session_id)

        revoked_keys = [
            key for key in self._grants if key[0] == agent_id and key[1] == session_id
        ]

        for key in revoked_keys:
            del self._grants[key]

            logger.info(
                "Session permission revoked: agent=%s session=%s permission=%s",
                key[0],
                key[1],
                key[2],
            )

        return len(revoked_keys)

    def cleanup_expired(self):
        """Supprime toutes les permissions expirées."""

        now = self._clock()

        expired_keys = [
            key for key, grant in self._grants.items() if now >= grant.expires_at
        ]

        for key in expired_keys:
            del self._grants[key]

            logger.info(
                "Expired permission removed: agent=%s session=%s permission=%s",
                key[0],
                key[1],
                key[2],
            )

        return len(expired_keys)
