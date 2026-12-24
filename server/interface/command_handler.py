import asyncio

from server.services.audit_logger import display
from shared.diagnostics import DIAGNOSTICS, get_diagnostic, parse_arguments
from shared.file_search import parse_search


class CommandHandler:
    """Interprète les commandes de l'opérateur.

    Les commandes s'exécutent dans la boucle asyncio du serveur. Seule la
    saisie d'une confirmation est déléguée à un thread : l'état partagé
    (sessions, demandes) n'est donc jamais modifié depuis un autre thread.
    """

    def __init__(self, server):
        self.server = server
        self.selected_agent = None
        self.running = True

    async def execute(self, command):
        parts = command.strip().split()

        if not parts:
            return

        action = parts[0].lower()
        arguments = parts[1:]

        if action == "help":
            from server.interface.formatter import show_help

            show_help()

        elif action == "sessions":
            from server.interface.formatter import show_sessions

            show_sessions(self.server.sessions.list_sessions())

        elif action == "interact":
            self._interact(arguments)

        elif action == "info":
            self._show_info()

        elif action == "network":
            self._read_network(" ".join(arguments))

        elif action == "diagnostics":
            from server.interface.formatter import show_diagnostics

            show_diagnostics(DIAGNOSTICS.values())

        elif action == "run":
            self._run_diagnostic(arguments)

        elif action == "audit":
            self._start_audit()

        elif action == "screenshot":
            self._capture_screen(" ".join(arguments))

        elif action == "photo":
            self._take_photo(" ".join(arguments))

        elif action == "search":
            self._search_files(command.strip()[len(action) :])

        elif action == "files":
            from server.interface.formatter import show_outgoing_files

            files = self.server.outgoing_files
            show_outgoing_files(files.root, files.list_files())

        elif action == "push":
            # Texte brut : un nom de fichier peut contenir des espaces.
            self._push_file(command.strip()[len(action) :].strip())

        elif action == "cancel":
            self._cancel_push()

        elif action == "requests":
            self._show_transfer_requests()

        elif action == "approve":
            await self._approve_transfer(arguments)

        elif action == "deny":
            await self._deny_transfer(arguments)

        elif action == "permissions":
            self._show_permissions()

        elif action == "revoke":
            self._revoke_permission(arguments)

        elif action == "back":
            self.selected_agent = None
            display("[*] Returned to main console.")

        elif action == "exit":
            self.running = False

        else:
            display(f"[!] Unknown command: {action}")
            display("[*] Type 'help' to see available commands.")

    def _interact(self, arguments):
        if len(arguments) != 1:
            display("[!] Usage: interact <agent_id>")
            return

        agent_id = arguments[0]
        session = self.server.sessions.get_session(agent_id)

        if session is None:
            display(f"[!] Agent not found: {agent_id}")
            return

        self.selected_agent = agent_id

        display(f"[+] Selected agent: {agent_id}")
        display("[*] Type 'info' to inspect the session or 'back' to return.")

    def _get_selected_session(self):
        if not self.selected_agent:
            display("[!] Select an agent first using 'interact <agent_id>'.")
            return None

        session = self.server.sessions.get_session(self.selected_agent)

        if session is None:
            display("[!] This agent is no longer connected.")
            self.selected_agent = None

        return session

    def _show_info(self):
        session = self._get_selected_session()

        if session is None:
            return

        from server.interface.formatter import show_agent_info

        show_agent_info(session)

    def _read_network(self, reason):
        """Demande les informations réseau ; le résultat s'affiche à réception."""

        session = self._get_selected_session()

        if session is None:
            return

        if not self.server.remote_operations.start_network_read(session, reason):
            display("[!] Une opération est déjà en cours pour cet agent.")

    def _run_diagnostic(self, arguments):
        """Lance un diagnostic du catalogue ; le résultat s'affiche à réception."""

        session = self._get_selected_session()

        if session is None:
            return

        if not arguments:
            display("[!] Usage : run <diagnostic> [paramètres]. Voir 'diagnostics'.")
            return

        try:
            diagnostic = get_diagnostic(arguments[0].lower())
            parameters = parse_arguments(diagnostic, arguments[1:])
        except ValueError as error:
            display(f"[!] {error}")
            return

        if not self.server.remote_operations.start_diagnostic(
            session, diagnostic, parameters
        ):
            display("[!] Une opération est déjà en cours pour cet agent.")

    def _start_audit(self):
        session = self._get_selected_session()

        if session is None:
            return

        if not self.server.remote_operations.start_audit(session):
            display("[!] Une opération est déjà en cours pour cet agent.")

    def _capture_screen(self, reason):
        session = self._get_selected_session()

        if session is None:
            return

        if not self.server.remote_operations.start_capture(session, reason):
            display("[!] Une opération est déjà en cours pour cet agent.")

    def _take_photo(self, reason):
        session = self._get_selected_session()

        if session is None:
            return

        if not self.server.remote_operations.start_photo(session, reason):
            display("[!] Une opération est déjà en cours pour cet agent.")

    def _search_files(self, text):
        """Cherche des fichiers dans les dossiers autorisés par le poste."""

        session = self._get_selected_session()

        if session is None:
            return

        try:
            criteria = parse_search(text)
        except ValueError as error:
            display(f"[!] {error}")
            return

        if not self.server.remote_operations.start_search(session, criteria):
            display("[!] Une opération est déjà en cours pour cet agent.")

    def _push_file(self, filename):
        """Propose un fichier ; l'utilisateur du poste accepte ou refuse."""

        session = self._get_selected_session()

        if session is None:
            return

        if not filename:
            display("[!] Usage : push <fichier>. Voir 'files'.")
            return

        if not self.server.remote_operations.start_push(session, filename):
            display("[!] Une opération est déjà en cours pour cet agent.")

    def _cancel_push(self):
        session = self._get_selected_session()

        if session is None:
            return

        if not self.server.remote_operations.cancel_push(session):
            display("[!] Aucun envoi à annuler pour cet agent.")

    def _show_permissions(self):
        from server.interface.formatter import show_permissions

        manager = self.server.permission_manager

        show_permissions(
            [
                (grant, manager.remaining_seconds(grant))
                for grant in manager.list_active()
            ]
        )

    def _revoke_permission(self, arguments):
        """Révoque immédiatement : retirer un accès ne demande pas confirmation."""

        if len(arguments) != 1:
            display("[!] Usage: revoke <permission_id>")
            return

        grant = self.server.permission_manager.revoke_grant(arguments[0])

        if grant is None:
            display("[!] Permission inconnue ou expirée.")
            return

        display(f"[+] Permission révoquée : {grant.permission} ({grant.agent_id})")

    def _show_transfer_requests(self):
        requests = self.server.transfer_authorization.requests

        display("\n========== TRANSFER REQUESTS ==========")

        if not requests:
            display("[*] Aucune demande de transfert.")
            display("=======================================")
            return

        for request in requests.values():
            display(f"\nRequest ID : {request.request_id}")
            display(f"Agent      : {request.agent_id}")
            display(f"Session    : {request.session_id}")
            display(f"Filename   : {request.filename}")
            display(f"Size       : {request.expected_size} bytes")
            display(f"SHA-256    : {request.expected_sha256}")
            display(f"Status     : {request.status}")
            display(f"Expires    : {request.expires_at.isoformat()}")

        display("\n=======================================")

    @staticmethod
    async def _confirm(prompt):
        """Demande une confirmation sans bloquer les échanges avec les agents."""

        answer = await asyncio.to_thread(input, prompt)

        return answer.strip().lower() == "oui"

    def _is_request_session_active(self, request):
        session = self.server.sessions.get_session(request.agent_id)

        return session is not None and session.session_id == request.session_id

    async def _approve_transfer(self, arguments):
        if len(arguments) != 1:
            display("[!] Usage: approve <request_id>")
            return

        request_id = arguments[0]
        request = self.server.transfer_authorization.get_request(request_id)

        if request is None:
            display("[!] Demande inconnue.")
            return

        if request.status != "Pending":
            display(f"[!] Demande indisponible : {request.status}")
            return

        if not self._is_request_session_active(request):
            display("[!] Agent déconnecté.")
            return

        if not await self._confirm(
            f"Confirmer l'approbation de {request_id} ? (oui/non) : "
        ):
            display("[*] Approbation annulée.")
            return

        # La session a pu se terminer pendant la saisie. Le statut et
        # l'expiration de la demande sont revérifiés par approve().
        if not self._is_request_session_active(request):
            display("[!] Agent déconnecté pendant la confirmation.")
            return

        try:
            self.server.transfer_authorization.approve(
                request_id,
                operator_confirmed=True,
            )

            if not self.server.schedule_transfer_decision(
                request,
                approved=True,
            ):
                request.status = "Pending"
                display("[!] Impossible de transmettre la décision.")
                return

            display("[+] Demande approuvée.")
            display("[*] En attente de la confirmation locale du client.")

        except (ValueError, PermissionError, TimeoutError) as error:
            display(f"[!] Approbation impossible : {error}")

    async def _deny_transfer(self, arguments):
        if len(arguments) != 1:
            display("[!] Usage: deny <request_id>")
            return

        request_id = arguments[0]
        request = self.server.transfer_authorization.get_request(request_id)

        if request is None:
            display("[!] Demande inconnue.")
            return

        if request.status != "Pending":
            display(f"[!] Demande indisponible : {request.status}")
            return

        if not await self._confirm(
            f"Confirmer le refus de {request_id} ? (oui/non) : "
        ):
            display("[*] Refus annulé.")
            return

        try:
            self.server.transfer_authorization.deny(
                request_id,
                operator_confirmed=True,
            )

            if not self.server.schedule_transfer_decision(
                request,
                approved=False,
            ):
                display(
                    "[!] Demande refusée localement, "
                    "mais notification au client impossible."
                )
                return

            display("[+] Demande refusée et notification envoyée.")

        except (ValueError, PermissionError, TimeoutError) as error:
            display(f"[!] Refus impossible : {error}")
