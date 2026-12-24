"""Opérations à distance soumises au consentement local de l'utilisateur."""

import asyncio
from datetime import UTC, datetime

from server.services.audit_logger import logger
from server.services.pending_replies import PendingReplies
from shared.diagnostics import MAX_DIAGNOSTIC_OUTPUT, describe_operation
from shared.protocol import (
    CONSENT_REQUEST_TIMEOUT,
    ERROR_CONSENT_MISSING,
    ERROR_DESTINATION_NOT_ALLOWED,
    ERROR_OPERATION_FAILED,
    MESSAGE_CONSENT_REQUEST,
    MESSAGE_CONSENT_RESPONSE,
    MESSAGE_DIAGNOSTIC_REQUEST,
    MESSAGE_DIAGNOSTIC_RESULT,
    MESSAGE_NETWORK_INFO_REQUEST,
    MESSAGE_NETWORK_INFO_RESULT,
    PERMISSION_DURATION,
)
from shared.validators import sanitize_output, sanitize_text

NETWORK_READ = "network.read"

# Laisse à une réponse envoyée au dernier moment le temps d'arriver.
CONSENT_REPLY_MARGIN = 5
NETWORK_INFO_TIMEOUT = 30
# S'ajoute à la durée maximale que le client impose au diagnostic.
DIAGNOSTIC_REPLY_MARGIN = 5

ERROR_MESSAGES = {
    ERROR_DESTINATION_NOT_ALLOWED: "destination non autorisée sur ce poste",
    ERROR_CONSENT_MISSING: "aucun accord local actif",
    ERROR_OPERATION_FAILED: "échec de l'opération sur le poste",
}


def _explain(reply):
    """Traduit le code d'erreur d'un agent, sans afficher de texte inconnu."""

    error = reply.get("error")
    return ERROR_MESSAGES.get(error) if isinstance(error, str) else None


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
        return self._start(session, self.read_network, reason)

    def start_diagnostic(self, session, diagnostic, parameters):
        return self._start(session, self.run_diagnostic, diagnostic, parameters)

    def _start(self, session, operation, *arguments):
        """Lance une opération en tâche de fond, sans bloquer la console.

        Retourne False si une autre est déjà en cours : l'utilisateur local ne
        doit pas être harcelé de demandes.
        """

        if session.session_id in self._running:
            return False

        self._running[session.session_id] = asyncio.create_task(
            self._run(session, operation, *arguments)
        )
        return True

    async def _run(self, session, operation, *arguments):
        try:
            await operation(session, *arguments)
        except Exception:
            logger.exception("Remote operation failed: agent=%s", session.agent_id)
            self._notify("[!] Opération interrompue par une erreur.")
        finally:
            del self._running[session.session_id]

    async def read_network(self, session, reason=""):
        """Consulte le réseau d'un agent, avec l'accord de son utilisateur."""

        reply = await self._execute(
            session,
            label=NETWORK_READ,
            permission=NETWORK_READ,
            operation_id=None,
            consent_details={"reason": sanitize_text(reason, max_length=200)},
            request={"type": MESSAGE_NETWORK_INFO_REQUEST},
            reply_type=MESSAGE_NETWORK_INFO_RESULT,
            timeout=NETWORK_INFO_TIMEOUT,
        )

        if reply is None:
            return False

        network_info = reply.get("network_info")

        if not isinstance(network_info, dict):
            self._report_failure(session, NETWORK_READ, reply)
            return False

        session.network_info = self._validate_network_info(network_info)
        session.network_info_at = datetime.now(UTC).isoformat()

        self._log_completed(session, NETWORK_READ, success=True)
        self._notify(f"\n[+] Informations réseau de {session.agent_id}")
        self._display_network_info(session.network_info)
        return True

    async def run_diagnostic(self, session, diagnostic, parameters):
        """Exécute un diagnostic du catalogue sur le poste d'un agent.

        Retourne True si le poste a rendu un résultat, même négatif.
        """

        label = describe_operation(diagnostic, parameters)

        reply = await self._execute(
            session,
            label=label,
            permission=diagnostic.permission,
            operation_id=diagnostic.id,
            consent_details={"reason": "", "parameters": parameters},
            request={
                "type": MESSAGE_DIAGNOSTIC_REQUEST,
                "diagnostic": diagnostic.id,
                "parameters": parameters,
            },
            reply_type=MESSAGE_DIAGNOSTIC_RESULT,
            timeout=diagnostic.timeout + DIAGNOSTIC_REPLY_MARGIN,
        )

        if reply is None:
            return False

        success = reply.get("success")

        if not isinstance(success, bool):
            self._report_failure(session, label, reply)
            return False

        self._log_completed(session, label, success)
        self._notify(
            f"\n[{'+' if success else '!'}] {session.agent_id} - {label} : "
            f"{'réussi' if success else 'échec'}\n"
            f"{sanitize_output(reply.get('output'), MAX_DIAGNOSTIC_OUTPUT)}"
        )
        return True

    def _report_failure(self, session, label, reply):
        logger.warning(
            "Operation refused by agent: agent=%s operation=%s error=%s",
            session.agent_id,
            label,
            sanitize_text(reply.get("error"), max_length=64),
        )
        self._notify(
            f"[!] {session.agent_id} - {label} : "
            f"{_explain(reply) or 'réponse invalide'}."
        )

    @staticmethod
    def _log_completed(session, label, success):
        logger.info(
            "Operation completed: agent=%s session=%s operation=%s success=%s",
            session.agent_id,
            session.session_id,
            label,
            success,
        )

    async def _execute(
        self,
        session,
        *,
        label,
        permission,
        operation_id,
        consent_details,
        request,
        reply_type,
        timeout,
    ):
        """Parcours commun : consentement, octroi, autorisation, exécution.

        Retourne la réponse de l'agent, ou None si l'opération n'a pas abouti ;
        l'opérateur en a alors déjà été informé.
        """

        agent_id = session.agent_id
        identity = (agent_id, session.session_id, permission, operation_id)

        try:
            if not self._permissions.check(*identity):
                if not await self._obtain_consent(
                    session, permission, operation_id, consent_details
                ):
                    return None

            if not self._permissions.authorize(*identity):
                self._notify(f"[!] Opération non autorisée : {agent_id}")
                return None

            reply = await self._replies.exchange(
                session, request, reply_type, self._send, timeout
            )

        except TimeoutError:
            logger.warning(
                "Operation timed out: agent=%s operation=%s", agent_id, label
            )
            self._notify(f"[!] {agent_id} - {label} : pas de résultat à temps.")
            return None

        except OSError as error:
            logger.warning(
                "Operation aborted: agent=%s operation=%s (%s)", agent_id, label, error
            )
            self._notify(f"[!] Session terminée : {agent_id}")
            return None

        # L'accord a pu être retiré pendant l'exécution.
        if not self._permissions.check(*identity):
            logger.warning(
                "Result discarded, no grant: agent=%s operation=%s", agent_id, label
            )
            self._notify(f"[!] Accord retiré, résultat ignoré : {agent_id}")
            return None

        return reply

    async def _obtain_consent(self, session, permission, operation_id, details):
        """Demande l'accord local et crée l'octroi. Le silence vaut refus."""

        audit = (session.agent_id, session.session_id, permission, operation_id or "-")

        logger.info(
            "Consent requested: agent=%s session=%s permission=%s operation=%s "
            "reason=%s",
            *audit,
            details["reason"] or "-",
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
                    "operation_id": operation_id,
                    **details,
                },
                MESSAGE_CONSENT_RESPONSE,
                self._send,
                CONSENT_REQUEST_TIMEOUT + CONSENT_REPLY_MARGIN,
            )
        except TimeoutError:
            logger.warning(
                "Consent expired: agent=%s session=%s permission=%s operation=%s",
                *audit,
            )
            self._notify(f"[!] Sans réponse de {session.agent_id} : demande expirée.")
            return False

        if reply.get("approved") is not True:
            automatic_cause = _explain(reply)
            logger.warning(
                "Consent refused: agent=%s session=%s permission=%s operation=%s by=%s",
                *audit,
                reply["error"] if automatic_cause else "local user",
            )
            cause = automatic_cause or "refus de l'utilisateur"
            self._notify(f"[!] {session.agent_id} : {cause}.")
            return False

        # La session a pu se fermer juste après la réponse.
        if self._sessions.get_session(session.agent_id) is not session:
            raise ConnectionError("Session closed.")

        logger.info(
            "Consent accepted: agent=%s session=%s permission=%s operation=%s", *audit
        )

        # L'opérateur a approuvé en lançant lui-même la commande.
        self._permissions.grant(
            session.agent_id,
            session.session_id,
            permission,
            operation_id=operation_id,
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
