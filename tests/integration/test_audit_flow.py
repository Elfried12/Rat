"""Audit de sécurité de bout en bout : vrai serveur, vrai client, TLS."""

import json

import pytest

from shared.security_audit import AUDIT_CHECKS

REPORT = [
    {"check": check_id, "status": "risk", "detail": "Désactivé."}
    for check_id in AUDIT_CHECKS
]


@pytest.fixture
def audits(monkeypatch):
    """Remplace la lecture de Windows ; compte les audits exécutés."""

    executed = []

    async def run_audit():
        executed.append(1)
        return REPORT

    monkeypatch.setattr("client.core.client.run_audit", run_audit)
    return executed


@pytest.fixture
def audit(lab, wait_until):
    server, client, _, handler = lab

    async def run(approved):
        await handler.execute("audit")
        await wait_until(client.consents.pending_requests)
        number = client.consents.pending_requests()[0].number
        await client._answer_consent(str(number), approved=approved)
        await wait_until(lambda: not server.remote_operations._running)

    return run


def saved_reports(server):
    return list(server.remote_operations._audit_reports.root.rglob("*.json"))


async def test_accepted_audit_is_displayed_and_saved(lab, audits, audit, capsys):
    server, client, _, _ = lab
    await audit(approved=True)

    output = capsys.readouterr().out
    assert "pour cette seule opération" in output
    assert "6 risque(s)" in output

    (path,) = saved_reports(server)
    assert json.loads(path.read_text(encoding="utf-8"))["checks"] == REPORT

    # Usage unique : plus aucun accord d'un côté ni de l'autre.
    assert client.consents.active_permissions() == {}
    assert server.permission_manager.list_active() == []


async def test_each_audit_needs_its_own_consent(lab, audits, audit):
    await audit(approved=True)
    await audit(approved=True)

    assert len(audits) == 2
    assert len(saved_reports(lab[0])) == 2


async def test_refused_audit_never_runs(lab, audits, audit):
    await audit(approved=False)

    assert audits == []
    assert saved_reports(lab[0]) == []


async def test_replayed_audit_request_is_blocked(lab, audits, audit, wait_until):
    """Le serveur ne peut pas réutiliser un accord déjà consommé."""

    server, client, session, _ = lab
    sent = []
    send = server.remote_operations._send

    async def record(session, message):
        sent.append(message)
        await send(session, message)

    server.remote_operations._send = record
    await audit(approved=True)

    request = next(m for m in sent if m["type"] == "SECURITY_AUDIT_REQUEST")
    await client._handle_security_audit_request(request)

    assert len(audits) == 1


async def test_consent_withdrawn_during_audit_blocks_the_report(
    lab, audits, audit, monkeypatch, capsys
):
    server, client, _, _ = lab

    async def withdraw_meanwhile():
        client.consents.revoke("security.audit")
        return REPORT

    monkeypatch.setattr("client.core.client.run_audit", withdraw_meanwhile)
    await audit(approved=True)

    assert "aucun accord local actif" in capsys.readouterr().out
    assert saved_reports(server) == []
