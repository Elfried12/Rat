"""Envoi d'un fichier du serveur vers le client : vrais programmes, TLS."""

import os

import pytest

from server.services import remote_operations

# Plusieurs blocs de 64 Ko, le dernier incomplet.
CONTENT = os.urandom(5 * 64 * 1024 + 123)


@pytest.fixture
def push(lab, wait_until):
    """Propose un fichier et retourne la demande vue par l'utilisateur."""

    server, client, _, handler = lab

    async def run(filename="mon rapport.txt", content=CONTENT):
        (server.outgoing_files.root / filename).write_bytes(content)
        await handler.execute(f"push {filename}")
        await wait_until(client.consents.pending_requests)
        return client.consents.pending_requests()[0]

    return run


@pytest.fixture
def wait_done(lab, wait_until):
    async def run():
        await wait_until(lambda: not lab[0].remote_operations._running)

    return run


def received(client):
    return sorted(path.name for path in client.receiver.root.iterdir())


async def test_accepted_file_is_received(lab, push, wait_done, capsys):
    server, client, _, _ = lab

    request = await push()
    assert "mon rapport.txt" in request.description
    assert received(client) == []

    await client._answer_consent(str(request.number), approved=True)
    await wait_done()

    assert received(client) == ["mon rapport.txt"]
    assert (client.receiver.root / "mon rapport.txt").read_bytes() == CONTENT
    assert "reçu et vérifié" in capsys.readouterr().out
    # Usage unique : rien ne reste autorisé.
    assert server.permission_manager.list_active() == []


async def test_executable_is_accepted_after_a_warning(lab, push, wait_done):
    _, client, _, _ = lab

    request = await push("outil.exe", b"MZ")
    assert "ATTENTION" in request.description

    await client._answer_consent(str(request.number), approved=True)
    await wait_done()

    assert received(client) == ["outil.exe"]


async def test_refused_file_is_not_sent(lab, push, wait_done, capsys):
    _, client, _, _ = lab

    request = await push()
    await client._answer_consent(str(request.number), approved=False)
    await wait_done()

    assert received(client) == []
    assert "refus de l'utilisateur" in capsys.readouterr().out


async def test_second_file_needs_a_second_consent(lab, push, wait_done):
    _, client, _, _ = lab

    first = await push()
    await client._answer_consent(str(first.number), approved=True)
    await wait_done()

    assert (await push("autre.txt")).number > first.number


async def test_operator_cancels_while_user_decides(lab, push, wait_until, wait_done):
    _, client, _, handler = lab

    request = await push()
    await handler.execute("cancel")
    await wait_done()
    await wait_until(lambda: not client.consents.pending_requests())

    # Accepter une demande annulée n'ouvre aucune réception.
    await client._answer_consent(str(request.number), approved=True)
    assert client.receiver.active_offer is None


@pytest.fixture
def interrupt_after_first_block(lab, monkeypatch):
    """Exécute une action juste après l'écriture du premier bloc."""

    client = lab[1]
    write = client.receiver.write

    def install(action):
        def write_then_act(transfer_id, chunk):
            write(transfer_id, chunk)
            monkeypatch.setattr(client.receiver, "write", write)
            action()

        monkeypatch.setattr(client.receiver, "write", write_then_act)

    return install


async def test_operator_cancels_during_transfer(
    lab, push, wait_until, wait_done, interrupt_after_first_block
):
    server, client, session, _ = lab
    interrupt_after_first_block(lambda: server.remote_operations.cancel_push(session))

    request = await push()
    await client._answer_consent(str(request.number), approved=True)
    await wait_done()
    await wait_until(lambda: client.receiver.active_offer is None)

    assert received(client) == []


async def test_user_cancels_during_transfer(
    lab, push, wait_done, interrupt_after_first_block, capsys
):
    _, client, _, _ = lab
    interrupt_after_first_block(client.receiver.abort)

    request = await push()
    await client._answer_consent(str(request.number), approved=True)
    await wait_done()

    assert received(client) == []
    assert "annulé ou expiré sur le poste" in capsys.readouterr().out


async def test_disconnection_deletes_the_partial_file(
    lab, push, wait_until, wait_done, monkeypatch
):
    server, client, _, _ = lab

    async def no_answer(message):
        pass

    monkeypatch.setattr(client, "_handle_file_push", no_answer)

    request = await push()
    await client._answer_consent(str(request.number), approved=True)
    assert len(received(client)) == 1

    await client._close_connection()
    await wait_done()

    assert received(client) == []


async def test_silent_client_does_not_block_the_server(
    lab, push, wait_until, wait_done, monkeypatch, capsys
):
    _, client, _, _ = lab

    async def no_answer(message):
        pass

    monkeypatch.setattr(client, "_handle_file_push", no_answer)
    monkeypatch.setattr(remote_operations, "FILE_PUSH_TIMEOUT", 0.05)

    request = await push()
    await client._answer_consent(str(request.number), approved=True)
    await wait_done()
    await wait_until(lambda: client.receiver.active_offer is None)

    assert received(client) == []
    assert "ne répond plus" in capsys.readouterr().out


async def test_client_ignores_a_server_that_skips_consent(lab):
    server, client, session, _ = lab
    refused = await server.remote_operations._push_message(
        session,
        "push",
        {"type": "FILE_PUSH_DATA", "transfer_id": "T1", "data": "UFJBUw=="},
    )

    assert refused is False
    assert received(client) == []


async def test_unavailable_file_disturbs_nobody(lab, wait_done, capsys):
    _, client, _, handler = lab

    await handler.execute("push absent.txt")
    await wait_done()

    assert "introuvable" in capsys.readouterr().out
    assert client.consents.pending_requests() == []


async def test_push_is_released_when_cancelled_before_it_starts(lab, wait_done):
    server, _, session, _ = lab

    assert server.remote_operations.cancel_push(session) is False
    assert server.remote_operations.start_push(session, "x.txt") is True
    assert server.remote_operations.cancel_push(session) is True
    await wait_done()
