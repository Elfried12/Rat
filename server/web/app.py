"""Interface web de l'opérateur, servie par aiohttp.

Lecture de l'état du serveur et déclenchement des actions de l'opérateur. Toute
action passe par le même circuit de consentement que la console : le poste
distant doit accepter chaque opération. L'accès est protégé par un jeton
(PRAS_WEB_TOKEN) transmis dans l'en-tête Authorization ; aucun cookie n'est
utilisé, ce qui met l'API à l'abri des requêtes forgées par un autre site.
"""

import hmac
import re
from pathlib import Path

from aiohttp import web

from shared.diagnostics import get_diagnostic, validate_parameters
from shared.file_search import validate_criteria

STATIC = Path(__file__).resolve().parent / "static"
SERVER = web.AppKey("server", object)

AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
STORED_NAME = re.compile(r"[A-Za-z0-9._-]{1,120}")

# Le contenu ne vient que de l'application ; aucune ressource externe.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; "
        "connect-src 'self'; img-src 'self' blob:; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


# --- Construction de l'état


def _session_view(agent_id, session):
    info = session.system_info or {}

    return {
        "agent_id": agent_id,
        "address": session.address,
        "status": session.status,
        "hostname": info.get("hostname", "Unknown"),
        "platform": info.get("platform", "Unknown"),
        "connected_at": session.connected_at,
        "last_seen": session.last_seen,
        "network_info_at": session.network_info_at,
    }


def _request_view(request):
    return {
        "request_id": request.request_id,
        "agent_id": request.agent_id,
        "filename": request.filename,
        "size": request.expected_size,
        "status": request.status,
        "expires_at": request.expires_at.isoformat(),
    }


def _permission_view(server, grant):
    return {
        "grant_id": grant.grant_id,
        "agent_id": grant.agent_id,
        "permission": grant.permission,
        "operation_id": grant.operation_id,
        "single_use": grant.single_use,
        "remaining_seconds": round(server.permission_manager.remaining_seconds(grant)),
    }


def build_snapshot(server, since):
    try:
        outgoing = [
            {"name": name, "size": size}
            for name, size in server.outgoing_files.list_files()
        ]
    except OSError:
        outgoing = []

    return {
        "sessions": [
            _session_view(agent_id, session)
            for agent_id, session in server.sessions.list_sessions().items()
        ],
        "requests": [
            _request_view(request)
            for request in server.transfer_authorization.requests.values()
        ],
        "permissions": [
            _permission_view(server, grant)
            for grant in server.permission_manager.list_active()
        ],
        "outgoing_files": outgoing,
        "events": server.events.since(since),
        "latest_event_id": server.events.latest_id,
    }


# --- Décision de transfert (bouton = confirmation de l'opérateur)


def apply_decision(server, request_id, approved):
    authorization = server.transfer_authorization
    request = authorization.get_request(request_id)

    if request is None:
        raise LookupError("Demande inconnue.")

    if request.status != "Pending":
        raise ValueError(f"Demande indisponible : {request.status}")

    session = server.sessions.get_session(request.agent_id)

    if session is None or session.session_id != request.session_id:
        raise ValueError("Agent déconnecté.")

    if approved:
        authorization.approve(request_id, operator_confirmed=True)
    else:
        authorization.deny(request_id, operator_confirmed=True)

    if not server.schedule_transfer_decision(request, approved=approved):
        # Comme la console : une approbation non transmise redevient en attente.
        if approved:
            request.status = "Pending"
        raise RuntimeError("Impossible de transmettre la décision au client.")


# --- Déclenchement d'une opération


def start_operation(server, session, body):
    """Valide puis lance une opération. Retourne True si elle a démarré."""

    operations = server.remote_operations
    op = body.get("op")

    if op == "network":
        return operations.start_network_read(session, body.get("reason", ""))

    if op == "audit":
        return operations.start_audit(session)

    if op == "screenshot":
        return operations.start_capture(session, body.get("reason", ""))

    if op == "photo":
        return operations.start_photo(session, body.get("reason", ""))

    if op == "diagnostic":
        diagnostic = get_diagnostic(body.get("diagnostic"))
        parameters = validate_parameters(diagnostic, body.get("parameters"))
        return operations.start_diagnostic(session, diagnostic, parameters)

    if op == "search":
        return operations.start_search(session, validate_criteria(body.get("criteria")))

    if op == "push":
        filename = body.get("filename")
        if not isinstance(filename, str):
            raise ValueError("Nom de fichier manquant.")
        return operations.start_push(session, filename)

    raise ValueError("Opération inconnue.")


# --- Fichiers enregistrés (lecture bornée au dossier de l'agent)


def _agent_directory(root, agent_id):
    directory = (root / agent_id).resolve()

    if directory.parent != root.resolve() or not directory.is_dir():
        return None

    return directory


def _stored_file(root, agent_id, name, suffix):
    if not STORED_NAME.fullmatch(name) or not name.endswith(suffix):
        return None

    directory = _agent_directory(root, agent_id)

    if directory is None:
        return None

    path = (directory / name).resolve()

    if path.parent != directory or not path.is_file():
        return None

    return path


# --- Points d'entrée HTTP


def _server(request):
    return request.app[SERVER]


def _agent_id(request):
    agent_id = request.match_info["agent_id"]

    if not AGENT_ID.fullmatch(agent_id):
        raise web.HTTPNotFound()

    return agent_id


def _session(request):
    session = _server(request).sessions.get_session(_agent_id(request))

    if session is None:
        raise web.HTTPNotFound(reason="Agent inconnu.")

    return session


async def _body(request):
    try:
        body = await request.json()
    except ValueError as error:
        raise web.HTTPBadRequest(reason="Corps JSON invalide.") from error

    if not isinstance(body, dict):
        raise web.HTTPBadRequest(reason="Objet JSON attendu.")

    return body


async def handle_index(request):
    return web.FileResponse(STATIC / "index.html")


async def handle_asset(request):
    name = request.match_info["name"]
    allowed = {"app.js": "text/javascript", "style.css": "text/css"}

    if name not in allowed:
        raise web.HTTPNotFound()

    return web.FileResponse(
        STATIC / name, headers={"Content-Type": f"{allowed[name]}; charset=utf-8"}
    )


async def handle_state(request):
    since = request.query.get("since", 0)
    return web.json_response(build_snapshot(_server(request), since))


async def handle_decision(request):
    body = await _body(request)
    approved = body.get("approved")

    if not isinstance(approved, bool):
        raise web.HTTPBadRequest(reason="Champ 'approved' booléen attendu.")

    try:
        apply_decision(_server(request), request.match_info["request_id"], approved)
    except LookupError as error:
        raise web.HTTPNotFound(reason=str(error)) from error
    except (ValueError, RuntimeError) as error:
        raise web.HTTPConflict(reason=str(error)) from error

    return web.json_response({"ok": True})


async def handle_revoke(request):
    grant = _server(request).permission_manager.revoke_grant(
        request.match_info["grant_id"]
    )

    if grant is None:
        raise web.HTTPNotFound(reason="Permission inconnue ou expirée.")

    return web.json_response({"ok": True})


async def handle_operation(request):
    session = _session(request)
    body = await _body(request)

    try:
        started = start_operation(_server(request), session, body)
    except ValueError as error:
        raise web.HTTPBadRequest(reason=str(error)) from error

    if not started:
        raise web.HTTPConflict(reason="Une opération est déjà en cours.")

    return web.json_response({"ok": True})


async def handle_network(request):
    session = _session(request)
    return web.json_response(
        {"network_info": session.network_info, "collected_at": session.network_info_at}
    )


async def handle_images(request):
    server = _server(request)
    directory = _agent_directory(server.captures.root, _agent_id(request))
    names = (
        sorted((path.name for path in directory.glob("*.jpg")), reverse=True)
        if directory is not None
        else []
    )
    return web.json_response({"images": names})


async def handle_image(request):
    server = _server(request)
    path = _stored_file(
        server.captures.root, _agent_id(request), request.match_info["name"], ".jpg"
    )

    if path is None:
        raise web.HTTPNotFound()

    return web.FileResponse(path, headers={"Content-Type": "image/jpeg"})


async def handle_audits(request):
    server = _server(request)
    directory = _agent_directory(server.audit_reports.root, _agent_id(request))
    names = (
        sorted((path.name for path in directory.glob("*.json")), reverse=True)
        if directory is not None
        else []
    )
    return web.json_response({"audits": names})


async def handle_audit(request):
    server = _server(request)
    path = _stored_file(
        server.audit_reports.root,
        _agent_id(request),
        request.match_info["name"],
        ".json",
    )

    if path is None:
        raise web.HTTPNotFound()

    return web.FileResponse(path, headers={"Content-Type": "application/json"})


# --- Application


def _auth_middleware(token):
    @web.middleware
    async def middleware(request, handler):
        if request.path.startswith("/api/"):
            header = request.headers.get("Authorization", "")
            provided = (
                header.removeprefix("Bearer ") if header.startswith("Bearer ") else ""
            )

            if not hmac.compare_digest(provided, token):
                return web.json_response({"error": "unauthorized"}, status=401)

        return await handler(request)

    return middleware


async def _apply_security_headers(request, response):
    for key, value in SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)


def create_app(server, token):
    app = web.Application(middlewares=[_auth_middleware(token)])
    app[SERVER] = server
    app.on_response_prepare.append(_apply_security_headers)

    app.add_routes(
        [
            web.get("/", handle_index),
            web.get("/{name}", handle_asset),
            web.get("/api/state", handle_state),
            web.post("/api/requests/{request_id}/decision", handle_decision),
            web.post("/api/permissions/{grant_id}/revoke", handle_revoke),
            web.post("/api/agents/{agent_id}/operations", handle_operation),
            web.get("/api/agents/{agent_id}/network", handle_network),
            web.get("/api/agents/{agent_id}/images", handle_images),
            web.get("/api/agents/{agent_id}/images/{name}", handle_image),
            web.get("/api/agents/{agent_id}/audits", handle_audits),
            web.get("/api/agents/{agent_id}/audits/{name}", handle_audit),
        ]
    )
    return app


async def start_web(server, host, port, token, ssl_context=None):
    """Démarre le serveur web et retourne son runner, à nettoyer à l'arrêt."""

    runner = web.AppRunner(create_app(server, token), access_log=None)
    await runner.setup()

    try:
        site = web.TCPSite(runner, host, port, ssl_context=ssl_context)
        await site.start()
    except BaseException:
        # Un démarrage à moitié fait ne doit pas laisser de ressource ouverte.
        await runner.cleanup()
        raise

    return runner
