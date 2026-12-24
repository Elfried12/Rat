"""Opérations à distance soumises au consentement local de l'utilisateur."""

import asyncio
import base64
import uuid
from datetime import UTC, datetime

from server.services.audit_logger import logger
from server.services.pending_replies import PendingReplies
from server.services.permission_manager import SINGLE_USE_PERMISSIONS
from shared.diagnostics import MAX_DIAGNOSTIC_OUTPUT, describe_operation
from shared.file_search import MAX_SEARCH_RESULTS, describe_criteria
from shared.protocol import (
    CAPTURE_DECISION_TIMEOUT,
    CONSENT_REQUEST_TIMEOUT,
    ERROR_CAMERA_UNAVAILABLE,
    ERROR_CAPTURE_DECLINED,
    ERROR_CONSENT_MISSING,
    ERROR_DESTINATION_NOT_ALLOWED,
    ERROR_INTEGRITY,
    ERROR_OPERATION_FAILED,
    ERROR_REQUEST_REJECTED,
    ERROR_TRANSFER_CANCELLED,
    MAX_CAPTURE_SIZE,
    MAX_TRANSFER_CHUNK_SIZE,
    MESSAGE_CAMERA_SNAPSHOT_REQUEST,
    MESSAGE_CAMERA_SNAPSHOT_RESULT,
    MESSAGE_CONSENT_REQUEST,
    MESSAGE_CONSENT_RESPONSE,
    MESSAGE_DIAGNOSTIC_REQUEST,
    MESSAGE_DIAGNOSTIC_RESULT,
    MESSAGE_FILE_PUSH_ACK,
    MESSAGE_FILE_PUSH_CANCEL,
    MESSAGE_FILE_PUSH_COMPLETE,
    MESSAGE_FILE_PUSH_DATA,
    MESSAGE_FILE_SEARCH_REQUEST,
    MESSAGE_FILE_SEARCH_RESULT,
    MESSAGE_NETWORK_INFO_REQUEST,
    MESSAGE_NETWORK_INFO_RESULT,
    MESSAGE_SCREEN_CAPTURE_REQUEST,
    MESSAGE_SCREEN_CAPTURE_RESULT,
    MESSAGE_SECURITY_AUDIT_REQUEST,
    MESSAGE_SECURITY_AUDIT_RESULT,
    PERMISSION_DURATION,
)
from shared.security_audit import validate_report
from shared.validators import sanitize_output, sanitize_text

NETWORK_READ = "network.read"
FILE_SEARCH = "files.search"
SECURITY_AUDIT = "security.audit"
SCREEN_CAPTURE = "screen.capture"
CAMERA_SNAPSHOT = "camera.snapshot"
FILE_PUSH = "transfer.server_to_client"
PUSH_TASK_NAME = "pras-file-push"

# Laisse à une réponse envoyée au dernier moment le temps d'arriver.
CONSENT_REPLY_MARGIN = 5
NETWORK_INFO_TIMEOUT = 30
# S'ajoute à la durée maximale que le client impose au diagnostic.
DIAGNOSTIC_REPLY_MARGIN = 5
# Délai d'acquittement de chaque bloc.
FILE_PUSH_TIMEOUT = 30
FILE_SEARCH_TIMEOUT = 30
SECURITY_AUDIT_TIMEOUT = 60
# Délai avant capture, décision de l'utilisateur, encodage et envoi.
IMAGE_TIMEOUT = CAPTURE_DECISION_TIMEOUT + 40

ERROR_MESSAGES = {
    ERROR_DESTINATION_NOT_ALLOWED: "destination non autorisée sur ce poste",
    ERROR_CONSENT_MISSING: "aucun accord local actif",
    ERROR_OPERATION_FAILED: "échec de l'opération sur le poste",
    ERROR_REQUEST_REJECTED: "demande rejetée automatiquement par le poste",
    ERROR_TRANSFER_CANCELLED: "transfert annulé ou expiré sur le poste",
    ERROR_CAPTURE_DECLINED: "image non partagée par l'utilisateur",
    ERROR_CAMERA_UNAVAILABLE: "aucune caméra utilisable sur le poste",
    ERROR_INTEGRITY: "fichier corrompu, supprimé par le poste",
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
        display_audit_report=None,
        audit_reports=None,
        captures=None,
        photos=None,
        display_search_results=None,
        outgoing_files=None,
        notify=print,
    ):
        self._permissions = permission_manager
        self._sessions = sessions
        self._send = send
        self._validate_network_info = validate_network_info
        self._display_network_info = display_network_info
        self._display_audit_report = display_audit_report
        self._audit_reports = audit_reports
        self._captures = captures
        self._photos = photos
        self._display_search_results = display_search_results
        self._outgoing_files = outgoing_files
        self._notify = notify

        self._replies = PendingReplies()
        self._running = {}

    def start_network_read(self, session, reason=""):
        return self._start(session, self.read_network, reason)

    def start_diagnostic(self, session, diagnostic, parameters):
        return self._start(session, self.run_diagnostic, diagnostic, parameters)

    def start_audit(self, session):
        return self._start(session, self.run_audit)

    def start_capture(self, session, reason=""):
        return self._start(session, self.capture_screen, reason)

    def start_photo(self, session, reason=""):
        return self._start(session, self.take_photo, reason)

    def start_search(self, session, criteria):
        return self._start(session, self.search_files, criteria)

    def start_push(self, session, filename):
        return self._start(session, self.push_file, filename, name=PUSH_TASK_NAME)

    def cancel_push(self, session):
        """Annule l'envoi en cours. Retourne False s'il n'y en a pas."""

        task = self._running.get(session.session_id)

        if task is None or task.get_name() != PUSH_TASK_NAME:
            return False

        return task.cancel()

    def _start(self, session, operation, *arguments, name=None):
        """Lance une opération en tâche de fond, sans bloquer la console.

        Retourne False si une autre est déjà en cours : l'utilisateur local ne
        doit pas être harcelé de demandes.
        """

        if session.session_id in self._running:
            return False

        task = asyncio.create_task(self._run(session, operation, *arguments), name=name)
        self._running[session.session_id] = task

        # Exécuté même si la tâche est annulée avant d'avoir commencé.
        task.add_done_callback(lambda _: self._running.pop(session.session_id))
        return True

    async def _run(self, session, operation, *arguments):
        try:
            await operation(session, *arguments)
        except Exception:
            logger.exception("Remote operation failed: agent=%s", session.agent_id)
            self._notify("[!] Opération interrompue par une erreur.")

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

    async def run_audit(self, session):
        """Demande un audit de sécurité, l'affiche et conserve le rapport."""

        operation_id = uuid.uuid4().hex
        label = "audit de sécurité"

        reply = await self._execute(
            session,
            label=label,
            permission=SECURITY_AUDIT,
            operation_id=operation_id,
            consent_details={"reason": ""},
            request={
                "type": MESSAGE_SECURITY_AUDIT_REQUEST,
                "operation_id": operation_id,
            },
            reply_type=MESSAGE_SECURITY_AUDIT_RESULT,
            timeout=SECURITY_AUDIT_TIMEOUT,
        )

        if reply is None:
            return False

        try:
            checks = validate_report(reply.get("report"))
        except ValueError:
            self._report_failure(session, label, reply)
            return False

        self._log_completed(session, label, success=True)
        self._notify(f"\n[+] {session.agent_id} - {label} terminé")
        self._display_audit_report(checks)

        try:
            path = await asyncio.to_thread(self._audit_reports.save, session, checks)
        except (OSError, ValueError) as error:
            logger.error("Audit report not saved: %s", error)
            self._notify(f"[!] Rapport non enregistré : {error}")
        else:
            logger.info("Audit report saved: %s", path.name)
            self._notify(f"[*] Rapport enregistré : {path}")

        return True

    async def capture_screen(self, session, reason=""):
        return await self._request_image(
            session,
            reason,
            label="capture d'écran",
            permission=SCREEN_CAPTURE,
            request_type=MESSAGE_SCREEN_CAPTURE_REQUEST,
            reply_type=MESSAGE_SCREEN_CAPTURE_RESULT,
            storage=self._captures,
        )

    async def take_photo(self, session, reason=""):
        return await self._request_image(
            session,
            reason,
            label="photo par webcam",
            permission=CAMERA_SNAPSHOT,
            request_type=MESSAGE_CAMERA_SNAPSHOT_REQUEST,
            reply_type=MESSAGE_CAMERA_SNAPSHOT_RESULT,
            storage=self._photos,
        )

    async def _request_image(
        self,
        session,
        reason,
        *,
        label,
        permission,
        request_type,
        reply_type,
        storage,
    ):
        """Demande une image. Elle n'arrive que si l'utilisateur la partage."""

        operation_id = uuid.uuid4().hex

        reply = await self._execute(
            session,
            label=label,
            permission=permission,
            operation_id=operation_id,
            consent_details={"reason": sanitize_text(reason, max_length=200)},
            request={
                "type": request_type,
                "operation_id": operation_id,
            },
            reply_type=reply_type,
            timeout=IMAGE_TIMEOUT,
        )

        if reply is None:
            return False

        content = self._decode_capture(reply.get("image"))

        if content is None:
            self._report_failure(session, label, reply)
            return False

        try:
            path = await asyncio.to_thread(storage.save, session.agent_id, content)
        except (OSError, ValueError) as error:
            logger.error("Image not saved: %s", error)
            self._notify(f"[!] Image non enregistrée : {error}")
            return False

        self._log_completed(session, label, success=True)
        logger.info("Image saved: %s", path.name)
        self._notify(f"\n[+] {session.agent_id} - {label} enregistrée : {path}")
        return True

    @staticmethod
    def _decode_capture(image):
        """Décode une image JPEG bornée, ou retourne None.

        Le contenu n'est pas interprété : analyser une image venue d'un agent
        exposerait le serveur aux failles du décodeur.
        """

        if not isinstance(image, str) or len(image) > MAX_CAPTURE_SIZE * 4 // 3 + 4:
            return None

        try:
            content = base64.b64decode(image, validate=True)
        except ValueError:
            return None

        is_jpeg = content.startswith(b"\xff\xd8\xff") and content.endswith(b"\xff\xd9")
        return content if is_jpeg and len(content) <= MAX_CAPTURE_SIZE else None

    async def search_files(self, session, criteria):
        """Cherche des fichiers sur le poste ; ne reçoit que leurs références."""

        label = f"recherche ({describe_criteria(criteria)})"

        reply = await self._execute(
            session,
            label=label,
            permission=FILE_SEARCH,
            operation_id=None,
            consent_details={"reason": "", "parameters": criteria},
            request={"type": MESSAGE_FILE_SEARCH_REQUEST, "criteria": criteria},
            reply_type=MESSAGE_FILE_SEARCH_RESULT,
            timeout=FILE_SEARCH_TIMEOUT,
        )

        if reply is None:
            return False

        results = self._validate_search_results(reply.get("results"))

        if results is None:
            self._report_failure(session, label, reply)
            return False

        self._log_completed(session, label, success=True)
        self._notify(f"\n[+] {session.agent_id} - {label} : {len(results)} résultat(s)")
        self._display_search_results(results, reply.get("incomplete") is True)
        return True

    @staticmethod
    def _validate_search_results(results):
        """Retourne des résultats affichables, ou None si la réponse est invalide."""

        if not isinstance(results, list) or len(results) > MAX_SEARCH_RESULTS:
            return None

        validated = []

        for result in results:
            size = result.get("size") if isinstance(result, dict) else None

            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                return None

            validated.append(
                {
                    "path": sanitize_text(result.get("path"), max_length=300),
                    "size": size,
                    "modified": sanitize_text(result.get("modified"), max_length=16),
                }
            )

        return validated

    async def push_file(self, session, filename):
        """Propose un fichier à l'utilisateur, puis l'envoie s'il accepte."""

        try:
            file = await asyncio.to_thread(self._outgoing_files.load, filename)
        except (ValueError, OSError) as error:
            self._notify(f"[!] {error}")
            return False

        transfer_id = uuid.uuid4().hex
        label = f"push {file.name}"
        completed = False

        logger.info(
            "File push requested: agent=%s session=%s transfer=%s file=%s size=%s "
            "sha256=%s",
            session.agent_id,
            session.session_id,
            transfer_id,
            file.name,
            file.size,
            file.sha256,
        )

        try:
            completed = await self._push_with_consent(session, transfer_id, file, label)

        except TimeoutError:
            logger.warning(
                "File push timed out: agent=%s transfer=%s",
                session.agent_id,
                transfer_id,
            )
            self._notify(f"[!] {session.agent_id} - {label} : le poste ne répond plus.")

        except OSError as error:
            logger.warning(
                "File push aborted: agent=%s transfer=%s (%s)",
                session.agent_id,
                transfer_id,
                error,
            )
            self._notify(f"[!] Session terminée : {session.agent_id}")

        except asyncio.CancelledError:
            logger.info(
                "File push cancelled by operator: agent=%s transfer=%s",
                session.agent_id,
                transfer_id,
            )
            self._notify(f"[*] Envoi annulé : {file.name}")
            raise

        finally:
            if not completed:
                await self._cancel_remote_reception(session, transfer_id)

        return completed

    async def _push_with_consent(self, session, transfer_id, file, label):
        identity = (session.agent_id, session.session_id, FILE_PUSH, transfer_id)
        offer = {"filename": file.name, "size": file.size, "sha256": file.sha256}

        if not await self._obtain_consent(
            session, FILE_PUSH, transfer_id, {"reason": "", "parameters": offer}
        ):
            return False

        if not self._permissions.authorize(*identity):
            self._notify(f"[!] Opération non autorisée : {session.agent_id}")
            return False

        # Chaque bloc attend son accusé : le client impose son rythme et peut
        # arrêter le transfert à tout moment.
        for start in range(0, file.size, MAX_TRANSFER_CHUNK_SIZE):
            chunk = file.content[start : start + MAX_TRANSFER_CHUNK_SIZE]

            if not await self._push_message(
                session,
                label,
                {
                    "type": MESSAGE_FILE_PUSH_DATA,
                    "transfer_id": transfer_id,
                    "data": base64.b64encode(chunk).decode("ascii"),
                },
            ):
                return False

        if not await self._push_message(
            session,
            label,
            {"type": MESSAGE_FILE_PUSH_COMPLETE, "transfer_id": transfer_id},
        ):
            return False

        self._log_completed(session, label, success=True)
        self._notify(
            f"[+] {session.agent_id} - {file.name} reçu et vérifié ({file.size} octets)"
        )
        return True

    async def _push_message(self, session, label, message):
        reply = await self._replies.exchange(
            session, message, MESSAGE_FILE_PUSH_ACK, self._send, FILE_PUSH_TIMEOUT
        )

        if reply.get("ok") is True:
            return True

        self._report_failure(session, label, reply)
        return False

    async def _cancel_remote_reception(self, session, transfer_id):
        """Libère le client. Sans effet s'il a déjà abandonné le transfert."""

        try:
            await self._send(
                session,
                {"type": MESSAGE_FILE_PUSH_CANCEL, "transfer_id": transfer_id},
            )
        except OSError:
            # Session terminée : le client a déjà tout nettoyé.
            pass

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

        # L'accord a pu être retiré pendant l'exécution. Un octroi à usage unique
        # est déjà consommé : c'est alors le client qui bloque l'envoi.
        if permission not in SINGLE_USE_PERMISSIONS and not self._permissions.check(
            *identity
        ):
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
