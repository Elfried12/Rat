"""Diagnostics de bout en bout : vrai serveur, vrai client, TLS."""

import asyncio

import pytest


@pytest.fixture
async def service():
    """Service TCP local ; fournit son port."""

    server = await asyncio.start_server(
        lambda _, writer: writer.close(), "127.0.0.1", 0
    )
    yield server.sockets[0].getsockname()[1]
    server.close()


async def answer(client, wait_until, approved=True):
    await wait_until(client.consents.pending_requests)
    request = client.consents.pending_requests()[0]
    await client._answer_consent(str(request.number), approved=approved)
    return request


async def wait_done(server, wait_until):
    await wait_until(lambda: not server.remote_operations._running)


async def test_accepted_diagnostic_returns_its_result(lab, wait_until, service, capsys):
    server, client, _, handler = lab

    await handler.execute(f"run port 127.0.0.1 {service}")
    request = await answer(client, wait_until)
    await wait_done(server, wait_until)

    # L'utilisateur a vu exactement ce qui allait être exécuté.
    assert f"port 127.0.0.1 {service}" in request.description

    output = capsys.readouterr().out
    assert f"port 127.0.0.1 {service} : réussi" in output
    assert "accepte les connexions" in output


async def test_refused_diagnostic_never_runs(lab, wait_until, monkeypatch, capsys):
    server, client, _, handler = lab
    executed = []
    monkeypatch.setattr(client.diagnostics, "run", executed.append)

    await handler.execute("run disk")
    await answer(client, wait_until, approved=False)
    await wait_done(server, wait_until)

    assert executed == []
    assert server.permission_manager.list_active() == []
    assert "refus de l'utilisateur" in capsys.readouterr().out


async def test_forbidden_destination_does_not_disturb_the_user(lab, wait_until, capsys):
    server, client, _, handler = lab

    await handler.execute("run port 192.168.1.1 22")
    await wait_done(server, wait_until)

    output = capsys.readouterr().out
    assert "destination non autorisée sur ce poste" in output
    assert "DEMANDE DE L'OPÉRATEUR" not in output
    assert server.permission_manager.list_active() == []


async def test_consent_does_not_extend_the_destination_list(
    lab, wait_until, service, capsys
):
    """Un accord déjà donné ne permet pas de viser une autre machine."""

    server, client, _, handler = lab

    await handler.execute(f"run port 127.0.0.1 {service}")
    await answer(client, wait_until)
    await wait_done(server, wait_until)

    await handler.execute("run port 192.168.1.1 22")
    await wait_done(server, wait_until)

    assert "destination non autorisée sur ce poste" in capsys.readouterr().out


async def test_consent_for_one_diagnostic_does_not_cover_another(
    lab, wait_until, service
):
    """`port` et `disk` partagent une permission, pas un accord."""

    server, client, _, handler = lab

    await handler.execute(f"run port 127.0.0.1 {service}")
    await answer(client, wait_until)
    await wait_done(server, wait_until)

    await handler.execute("run disk")
    request = await answer(client, wait_until, approved=False)
    await wait_done(server, wait_until)

    assert request.operation_id == "disk"


async def test_client_blocks_a_server_that_skips_consent(
    lab, wait_until, monkeypatch, capsys
):
    server, client, session, handler = lab
    executed = []
    monkeypatch.setattr(client.diagnostics, "run", executed.append)
    server.permission_manager.grant(
        session.agent_id,
        session.session_id,
        "diagnostics.command",
        operator_confirmed=True,
        client_confirmed=True,
        operation_id="disk",
    )

    await handler.execute("run disk")
    await wait_done(server, wait_until)

    assert executed == []
    assert "aucun accord local actif" in capsys.readouterr().out
