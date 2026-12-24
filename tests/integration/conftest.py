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


async def _wait_until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.fixture
def wait_until():
    return _wait_until


@pytest.fixture
async def lab(tmp_path, monkeypatch):
    searchable = tmp_path / "documents"
    searchable.mkdir()
    certificate_file, key_file = write_certificate(tmp_path)

    for name, value in {
        "server.core.server.CERTIFICATE_FILE": certificate_file,
        "server.core.server.PRIVATE_KEY_FILE": key_file,
        "server.core.server.SHARED_TOKEN": "jeton-de-test",
        "server.core.server.HOST": "127.0.0.1",
        "server.core.server.PORT": 0,
        "server.core.server.AUDIT_ROOT": tmp_path / "audits",
        "server.core.server.CAPTURE_ROOT": tmp_path / "captures",
        "server.core.server.OUTGOING_ROOT": tmp_path / "outgoing",
        "client.core.client.CAPTURE_PREVIEW_ROOT": tmp_path / "previews",
        "client.core.client.RECEIVED_ROOT": tmp_path / "received",
        "client.core.client.SEARCH_DIRECTORIES": [searchable],
        "client.core.client.SHARED_TOKEN": "jeton-de-test",
        "client.core.client.get_network_info": lambda: NETWORK_INFO,
        "client.core.connection.CERTIFICATE_FILE": certificate_file,
        "client.core.connection.SERVER_HOST": "127.0.0.1",
    }.items():
        monkeypatch.setattr(name, value)

    server = PRASServer()
    server_task = asyncio.create_task(server.start())
    await _wait_until(lambda: server.server is not None)

    port = server.server.sockets[0].getsockname()[1]
    monkeypatch.setattr("client.core.connection.SERVER_PORT", port)

    client = PRASClient()
    await client._establish_connection()
    client_task = asyncio.create_task(client._run_connection())
    await _wait_until(lambda: server.sessions.count() == 1)

    session = next(iter(server.sessions.list_sessions().values()))
    handler = CommandHandler(server)
    await handler.execute(f"interact {session.agent_id}")

    yield server, client, session, handler

    await client.stop()
    await server.stop()
    server_task.cancel()
    await asyncio.gather(client_task, server_task, return_exceptions=True)
