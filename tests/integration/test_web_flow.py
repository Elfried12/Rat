"""API web de bout en bout, contre un vrai serveur PRAS et un vrai client."""

import hashlib

import pytest
from aiohttp.test_utils import TestClient, TestServer

from server.web.app import create_app
from shared.security_audit import AUDIT_CHECKS

TOKEN = "jeton-web-de-test"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
JPEG = b"\xff\xd8\xff\x00\xff\xd9"


@pytest.fixture
async def web(lab):
    """Client HTTP branché sur le serveur réel de la fixture `lab`."""

    server, agent, session, _ = lab
    client = TestClient(TestServer(create_app(server, TOKEN)))
    await client.start_server()

    yield server, agent, session, client

    await client.close()


def make_request(server, session, filename="rapport.txt", content=b"PRAS"):
    return server.transfer_authorization.create_request(
        agent_id=session.agent_id,
        session_id=session.session_id,
        filename=filename,
        expected_size=len(content),
        expected_sha256=hashlib.sha256(content).hexdigest(),
    )


def grant(server, session, permission="network.read", **extra):
    return server.permission_manager.grant(
        session.agent_id,
        session.session_id,
        permission,
        operator_confirmed=True,
        client_confirmed=True,
        **extra,
    )


# --- Authentification


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer faux"}])
async def test_api_requires_the_token(web, headers):
    _, _, _, client = web
    assert (await client.get("/api/state", headers=headers)).status == 401


async def test_static_pages_are_public(web):
    _, _, _, client = web

    assert (await client.get("/")).status == 200
    assert (await client.get("/app.js")).status == 200
    assert (await client.get("/inconnu.txt")).status == 404


async def test_security_headers_are_present(web):
    _, _, _, client = web
    response = await client.get("/api/state", headers=AUTH)

    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


# --- État


async def test_state_lists_the_connected_agent(web):
    _, _, session, client = web
    state = await (await client.get("/api/state", headers=AUTH)).json()

    assert [s["agent_id"] for s in state["sessions"]] == [session.agent_id]
    assert "latest_event_id" in state


# --- Décisions de transfert


async def test_approval_and_denial(web):
    server, _, session, client = web

    approved = make_request(server, session, "a.txt")
    response = await client.post(
        f"/api/requests/{approved.request_id}/decision",
        json={"approved": True},
        headers=AUTH,
    )
    assert response.status == 200
    assert approved.status == "Approved"

    denied = make_request(server, session, "b.txt")
    await client.post(
        f"/api/requests/{denied.request_id}/decision",
        json={"approved": False},
        headers=AUTH,
    )
    assert denied.status == "Denied"


async def test_decision_errors(web):
    server, _, session, client = web

    unknown = await client.post(
        "/api/requests/inconnu/decision", json={"approved": True}, headers=AUTH
    )
    assert unknown.status == 404

    request = make_request(server, session, "c.txt")
    request.status = "Consumed"
    conflict = await client.post(
        f"/api/requests/{request.request_id}/decision",
        json={"approved": True},
        headers=AUTH,
    )
    assert conflict.status == 409

    bad = await client.post(
        f"/api/requests/{request.request_id}/decision",
        json={"approved": "oui"},
        headers=AUTH,
    )
    assert bad.status == 400


# --- Permissions


async def test_revoke_permission(web):
    server, _, session, client = web
    granted = grant(server, session)

    response = await client.post(
        f"/api/permissions/{granted.grant_id}/revoke", headers=AUTH
    )
    assert response.status == 200
    assert server.permission_manager.list_active() == []

    missing = await client.post(
        f"/api/permissions/{granted.grant_id}/revoke", headers=AUTH
    )
    assert missing.status == 404


# --- Opérations


async def test_operation_triggers_a_consent_request(web, wait_until):
    _, agent, session, client = web

    response = await client.post(
        f"/api/agents/{session.agent_id}/operations",
        json={"op": "network", "reason": "via web"},
        headers=AUTH,
    )
    assert response.status == 200

    await wait_until(agent.consents.pending_requests)
    assert agent.consents.pending_requests()[0].permission == "network.read"


async def test_operation_rejects_unknown_agent_and_op(web):
    _, _, session, client = web

    missing = await client.post(
        "/api/agents/ABSENT/operations", json={"op": "audit"}, headers=AUTH
    )
    assert missing.status == 404

    unknown = await client.post(
        f"/api/agents/{session.agent_id}/operations",
        json={"op": "inconnue"},
        headers=AUTH,
    )
    assert unknown.status == 400


async def test_concurrent_operation_is_refused(web):
    _, _, session, client = web
    url = f"/api/agents/{session.agent_id}/operations"

    first = await client.post(url, json={"op": "audit"}, headers=AUTH)
    second = await client.post(url, json={"op": "audit"}, headers=AUTH)

    assert first.status == 200
    assert second.status == 409


# --- Fichiers enregistrés


async def test_images_are_listed_and_served(web):
    server, _, session, client = web
    server.captures.save(session.agent_id, JPEG)

    listing = await (
        await client.get(f"/api/agents/{session.agent_id}/images", headers=AUTH)
    ).json()
    assert len(listing["images"]) == 1

    image = await client.get(
        f"/api/agents/{session.agent_id}/images/{listing['images'][0]}", headers=AUTH
    )
    assert image.status == 200
    assert image.headers["Content-Type"] == "image/jpeg"
    assert await image.read() == JPEG


async def test_image_name_cannot_escape(web):
    _, _, session, client = web
    response = await client.get(
        f"/api/agents/{session.agent_id}/images/evil.png", headers=AUTH
    )
    assert response.status == 404


async def test_audit_report_is_listed_and_served(web):
    server, _, session, client = web
    checks = [
        {"check": check_id, "status": "ok", "detail": "x"} for check_id in AUDIT_CHECKS
    ]
    server.audit_reports.save(session, checks)

    listing = await (
        await client.get(f"/api/agents/{session.agent_id}/audits", headers=AUTH)
    ).json()
    assert len(listing["audits"]) == 1

    report = await (
        await client.get(
            f"/api/agents/{session.agent_id}/audits/{listing['audits'][0]}",
            headers=AUTH,
        )
    ).json()
    assert report["checks"] == checks
