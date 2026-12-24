"""Vrai serveur et vrai client, reliés par TLS, avec un certificat éphémère."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from client.core.client import PRASClient
from server.core.server import PRASServer
from server.interface.command_handler import CommandHandler

NETWORK_INFO = {
    "hostname": "PC-LAB",
    "interfaces": [
        {
            "name": "Ethernet",
            "is_up": True,
            "addresses": [{"type": "IPv4", "address": "192.168.1.10"}],
        }
    ],
}


def write_certificate(directory):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "PRAS-LAB")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("PRAS-LAB")]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    certificate_file = directory / "server.crt"
    key_file = directory / "server.key"
    certificate_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return certificate_file, key_file


async def wait_until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.fixture
async def lab(tmp_path, monkeypatch):
    certificate_file, key_file = write_certificate(tmp_path)

    for name, value in {
        "server.core.server.CERTIFICATE_FILE": certificate_file,
        "server.core.server.PRIVATE_KEY_FILE": key_file,
        "server.core.server.SHARED_TOKEN": "jeton-de-test",
        "server.core.server.HOST": "127.0.0.1",
        "server.core.server.PORT": 0,
        "client.core.client.SHARED_TOKEN": "jeton-de-test",
        "client.core.client.get_network_info": lambda: NETWORK_INFO,
        "client.core.connection.CERTIFICATE_FILE": certificate_file,
        "client.core.connection.SERVER_HOST": "127.0.0.1",
    }.items():
        monkeypatch.setattr(name, value)

    server = PRASServer()
    server_task = asyncio.create_task(server.start())
    await wait_until(lambda: server.server is not None)

    port = server.server.sockets[0].getsockname()[1]
    monkeypatch.setattr("client.core.connection.SERVER_PORT", port)

    client = PRASClient()
    await client._establish_connection()
    client_task = asyncio.create_task(client._run_connection())
    await wait_until(lambda: server.sessions.count() == 1)

    session = next(iter(server.sessions.list_sessions().values()))
    handler = CommandHandler(server)
    await handler.execute(f"interact {session.agent_id}")

    yield server, client, session, handler

    await client.stop()
    await server.stop()
    server_task.cancel()
    await asyncio.gather(client_task, server_task, return_exceptions=True)


async def ask_and_wait(client, handler):
    await handler.execute("network panne wifi")
    await wait_until(client.consents.pending_requests)

    return client.consents.pending_requests()[0].number


async def test_nothing_is_shared_at_connection(lab):
    server, _, session, _ = lab

    assert session.network_info == {}
    assert session.system_info["hostname"]
    assert server.permission_manager.list_active() == []


async def test_accepted_request_shares_network_info(lab, capsys):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler)
    assert "panne wifi" in capsys.readouterr().out
    assert session.network_info == {}

    await client._answer_consent(str(number), approved=True)
    await wait_until(lambda: session.network_info_at)

    address = session.network_info["interfaces"][0]["addresses"][0]["address"]
    assert address == "192.168.1.10"
    assert len(server.permission_manager.list_active()) == 1


async def test_refused_request_shares_nothing(lab):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler)
    await client._answer_consent(str(number), approved=False)
    await wait_until(lambda: not server.remote_operations._running)

    assert session.network_info == {}
    assert server.permission_manager.list_active() == []


async def test_client_blocks_a_server_that_skips_consent(lab):
    """Même si le serveur se croit autorisé, le client garde le dernier mot."""

    server, client, session, handler = lab
    server.permission_manager.grant(
        session.agent_id,
        session.session_id,
        "network.read",
        operator_confirmed=True,
        client_confirmed=True,
    )

    await handler.execute("network")
    await wait_until(lambda: not server.remote_operations._running)

    assert client.consents.pending_requests() == []
    assert session.network_info == {}


async def test_local_withdrawal_revokes_server_grant(lab):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler)
    await client._answer_consent(str(number), approved=True)
    await wait_until(lambda: session.network_info_at)

    await client._revoke_consent("network.read")
    await wait_until(lambda: not server.permission_manager.list_active())

    # Une nouvelle consultation exige un nouvel accord.
    assert await ask_and_wait(client, handler) > number


async def test_disconnection_clears_consent_on_both_sides(lab):
    server, client, session, handler = lab

    number = await ask_and_wait(client, handler)
    await client._answer_consent(str(number), approved=True)
    await wait_until(lambda: session.network_info_at)

    await client._close_connection()
    await wait_until(lambda: server.sessions.count() == 0)

    assert client.consents.active_permissions() == {}
    assert server.permission_manager.list_active() == []
