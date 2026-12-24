"""Opérations à distance soumises au consentement local de l'utilisateur."""

import asyncio
from datetime import UTC, datetime

from server.services.audit_logger import logger
from server.services.pending_replies import PendingReplies
from shared.protocol import (
    CONSENT_REQUEST_TIMEOUT,
    MESSAGE_CONSENT_REQUEST,
    MESSAGE_CONSENT_RESPONSE,
    MESSAGE_NETWORK_INFO_REQUEST,
    MESSAGE_NETWORK_INFO_RESULT,
    PERMISSION_DURATION,
)
from shared.validators import sanitize_text

NETWORK_READ = "network.read"

# Laisse à une réponse envoyée au dernier moment le temps d'arriver.
CONSENT_REPLY_MARGIN = 5
NETWORK_INFO_TIMEOUT = 30


class RemoteOperations:
    """Enchaîne consentement, octroi, autorisation et exécution."""

    def __init__(
        self,
        permission_manager,
        sessions,
        send,
        validate_network_info,
        display_network_info,
        notify=print,
    ):
        self._permissions = permission_manager
        self._sessions = sessions
        self._send = send
        self._validate_network_info = validate_network_info
        self._display_network_info = display_network_info
        self._notify = notify

        self._replies = PendingReplies()
        self._running = {}

    def start_network_read(self, session, reason=""):
        """Lance la consultation en tâche de fond, sans bloquer la console.

        Retourne False si une consultation est déjà en cours : l'utilisateur
        local ne doit pas être harcelé de demandes.
        """

        if session.session_id in self._running:
            return False

        self._running[session.session_id] = asyncio.create_task(
            self._run_network_read(session, reason)
        )
        return True

    async def _run_network_read(self, session, reason):
        try:
            await self.read_network(session, reason)
        except Exception:
            logger.exception("Network read failed: agent=%s", session.agent_id)
            self._notify("[!] Consultation réseau interrompue par une erreur.")
        finally:
            del self._running[session.session_id]

    async def read_network(self, session, reason=""):
        """Consulte le réseau d'un agent, avec l'accord de son utilisateur."""

        agent_id = session.agent_id
        identity = (agent_id, session.session_id, NETWORK_READ)

        try:
            if not self._permissions.check(*identity):
                if not await self._obtain_consent(session, NETWORK_READ, reason):
                    return False

            if not self._permissions.authorize(*identity):
                self._notify(f"[!] Consultation non autorisée : {agent_id}")
                return False

            reply = await self._replies.exchange(
                session,
                {"type": MESSAGE_NETWORK_INFO_REQUEST},
                MESSAGE_NETWORK_INFO_RESULT,
                self._send,
                NETWORK_INFO_TIMEOUT,
            )

        except TimeoutError:
            logger.warning("Network read timed out: agent=%s", agent_id)
            self._notify(f"[!] {agent_id} n'a pas transmis ses informations à temps.")
            return False

        except OSError as error:
            logger.warning("Network read aborted: agent=%s (%s)", agent_id, error)
            self._notify(f"[!] Session terminée : {agent_id}")
            return False

        # L'accord a pu être retiré pendant la collecte.
        if not self._permissions.check(*identity):
            logger.warning("Network data discarded: agent=%s no grant", agent_id)
            self._notify(f"[!] Accord retiré, données ignorées : {agent_id}")
            return False

        network_info = reply.get("network_info")

        if not isinstance(network_info, dict):
            logger.warning(
                "Network read refused by agent: agent=%s error=%s",
                agent_id,
                sanitize_text(reply.get("error"), max_length=64),
            )
            self._notify(f"[!] {agent_id} n'a pas pu fournir ses informations.")
            return False

        session.network_info = self._validate_network_info(network_info)
        session.network_info_at = datetime.now(UTC).isoformat()

        logger.info(
            "Network read completed: agent=%s session=%s",
            agent_id,
            session.session_id,
        )
        self._notify(f"\n[+] Informations réseau de {agent_id}")
        self._display_network_info(session.network_info)
        return True

    async def _obtain_consent(self, session, permission, reason):
        """Demande l'accord local et crée l'octroi. Le silence vaut refus."""

        reason = sanitize_text(reason, max_length=200)
        audit = (session.agent_id, session.session_id, permission)

        logger.info(
            "Consent requested: agent=%s session=%s permission=%s reason=%s",
            *audit,
            reason or "-",
        )
        self._notify(
            f"[*] Demande envoyée à {session.agent_id}. "
            f"Réponse attendue sous {CONSENT_REQUEST_TIMEOUT} s."
        )

        try:
            reply = await self._replies.exchange(
                session,
                {
                    "type": MESSAGE_CONSENT_REQUEST,
                    "permission": permission,
                    "reason": reason,
                },
                MESSAGE_CONSENT_RESPONSE,
                self._send,
                CONSENT_REQUEST_TIMEOUT + CONSENT_REPLY_MARGIN,
            )
        except TimeoutError:
            logger.warning("Consent expired: agent=%s session=%s permission=%s", *audit)
            self._notify(f"[!] Sans réponse de {session.agent_id} : demande expirée.")
            return False

        if reply.get("approved") is not True:
            logger.warning("Consent refused: agent=%s session=%s permission=%s", *audit)
            self._notify(f"[!] Demande refusée par l'utilisateur de {session.agent_id}")
            return False

        # La session a pu se fermer juste après la réponse.
        if self._sessions.get_session(session.agent_id) is not session:
            raise ConnectionError("Session closed.")

        logger.info("Consent accepted: agent=%s session=%s permission=%s", *audit)

        # L'opérateur a approuvé en lançant lui-même la commande.
        self._permissions.grant(
            *audit,
            duration_seconds=PERMISSION_DURATION,
            operator_confirmed=True,
            client_confirmed=True,
        )
        return True

    def handle_reply(self, session, message):
        """Reçoit une réponse d'agent. Une réponse inattendue est ignorée."""

        if not self._replies.resolve(session, message):
            logger.warning(
                "Unexpected or late reply ignored: agent=%s type=%s",
                session.agent_id,
                sanitize_text(message.get("type"), max_length=64),
            )

    def handle_consent_revoked(self, session, message):
        """Applique le retrait d'un accord par l'utilisateur local."""

        permission = message.get("permission")

        try:
            revoked = self._permissions.revoke(
                session.agent_id, session.session_id, permission
            )
        except PermissionError:
            revoked = False

        if revoked:
            self._notify(f"[*] {session.agent_id} a retiré son accord : {permission}")

    def close_session(self, session):
        self._replies.close_session(session.session_id)
