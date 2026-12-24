import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from client.modules import diagnostics as module
from client.modules.diagnostics import DestinationNotAllowedError, DiagnosticRunner
from client.services.consent_manager import LocalConsentManager
from server.services.permission_manager import ALLOWED_PERMISSIONS
from shared.diagnostics import (
    DIAGNOSTICS,
    MAX_DIAGNOSTIC_OUTPUT,
    parse_arguments,
    validate_parameters,
)
from shared.validators import normalize_destination, sanitize_output


@pytest.fixture
def runner():
    return DiagnosticRunner(["127.0.0.1", "PRAS-Lab.local"])


def fake_ping(monkeypatch, returncode=0, stdout="", windows=False):
    calls = []

    def run(command, **options):
        calls.append((command, options))
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")

    monkeypatch.setattr(module, "IS_WINDOWS", windows)
    monkeypatch.setattr(module.subprocess, "run", run)
    return calls


# --- Catalogue et paramètres


def test_every_diagnostic_uses_a_known_permission():
    assert {d.permission for d in DIAGNOSTICS.values()} <= ALLOWED_PERMISSIONS


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("::1", "::1"),
        ("PRAS-Lab.Local", "pras-lab.local"),
    ],
)
def test_valid_destinations(value, expected):
    assert normalize_destination(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "-n",
        "--help",
        "hote;whoami",
        "hote && dir",
        "hote|more",
        "$(whoami)",
        "hote\nautre",
        "hote\n",
        "a b",
        "fe80::1%eth0",
        "hote.",
        "a" * 64,
        "a." * 200 + "fr",
    ],
)
def test_dangerous_destinations_are_rejected(value):
    with pytest.raises(ValueError):
        normalize_destination(value)


@pytest.mark.parametrize("port", [0, 65536, -1, True, "80", 80.0, None])
def test_invalid_ports_are_rejected(port):
    with pytest.raises(ValueError):
        validate_parameters(
            DIAGNOSTICS["port"], {"destination": "127.0.0.1", "port": port}
        )


@pytest.mark.parametrize(
    "parameters", [None, [], {}, {"destination": "127.0.0.1", "option": "-t"}]
)
def test_unexpected_parameters_are_rejected(parameters):
    with pytest.raises(ValueError):
        validate_parameters(DIAGNOSTICS["ping"], parameters)


def test_console_arguments_are_parsed():
    assert parse_arguments(DIAGNOSTICS["port"], ["127.0.0.1", "443"]) == {
        "destination": "127.0.0.1",
        "port": 443,
    }


@pytest.mark.parametrize("arguments", [[], ["127.0.0.1"], ["127.0.0.1", "http"]])
def test_invalid_console_arguments(arguments):
    with pytest.raises(ValueError):
        parse_arguments(DIAGNOSTICS["port"], arguments)


def test_sanitize_output_keeps_lines_only():
    assert sanitize_output("un\r\ndeux\x1b[2J", 100) == "un\ndeux?[2J"


# --- Contrôles du client


@pytest.mark.parametrize("diagnostic_id", ["shell", "", None, ["ping"]])
def test_unknown_diagnostic_is_rejected(runner, diagnostic_id):
    with pytest.raises(ValueError):
        runner.check(diagnostic_id, {})


def test_destination_must_be_listed(runner):
    runner.check("ping", {"destination": "pras-lab.LOCAL"})

    with pytest.raises(DestinationNotAllowedError):
        runner.check("ping", {"destination": "192.168.1.1"})


def test_invalid_local_configuration_is_reported():
    with pytest.raises(ValueError):
        DiagnosticRunner(["127.0.0.1", "pas valide"])


def test_consent_rejects_a_mismatched_permission(runner):
    """Le serveur ne peut pas déguiser un diagnostic en un autre."""

    consents = LocalConsentManager(diagnostics=runner)

    with pytest.raises(PermissionError):
        consents.add_request(
            {
                "request_id": "REQ_1",
                "permission": "diagnostics.ping",
                "operation_id": "disk",
                "parameters": {},
            }
        )


def test_consent_shows_the_full_scope(runner):
    request = LocalConsentManager(diagnostics=runner).add_request(
        {
            "request_id": "REQ_1",
            "permission": "diagnostics.ping",
            "operation_id": "ping",
            "parameters": {"destination": "127.0.0.1"},
        }
    )

    assert "ping 127.0.0.1" in request.description
    assert "pras-lab.local" in request.description


# --- Exécution


async def run(runner, diagnostic_id, **parameters):
    return await runner.run(*runner.check(diagnostic_id, parameters))


async def test_ping_never_uses_a_shell(runner, monkeypatch):
    calls = fake_ping(monkeypatch)

    assert (await run(runner, "ping", destination="127.0.0.1"))[0] is True

    command, options = calls[0]
    assert isinstance(command, list)
    assert command[-1] == "127.0.0.1"
    assert not options.get("shell")


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("Réponse de 127.0.0.1 : octets=32 temps<1ms TTL=128", True),
        ("Réponse de 10.0.0.1 : Impossible de joindre l'hôte.", False),
    ],
)
async def test_windows_ping_is_judged_on_real_replies(
    runner, monkeypatch, output, expected
):
    calls = fake_ping(monkeypatch, stdout=output, windows=True)

    success, text = await run(runner, "ping", destination="127.0.0.1")

    assert success is expected
    assert text == output
    assert calls[0][0][0].lower().endswith(r"\system32\ping.exe")


async def test_silent_ping_failure_is_explained(runner, monkeypatch):
    fake_ping(monkeypatch, returncode=2)

    success, output = await run(runner, "ping", destination="127.0.0.1")

    assert success is False
    assert "code 2" in output


async def test_ping_timeout_is_reported(runner, monkeypatch):
    def run_too_long(command, timeout, **_):
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(module.subprocess, "run", run_too_long)

    success, output = await run(runner, "ping", destination="127.0.0.1")

    assert success is False
    assert "Délai" in output


async def test_output_is_limited(runner, monkeypatch):
    fake_ping(monkeypatch, stdout="A" * 100_000)

    _, output = await run(runner, "ping", destination="127.0.0.1")

    assert len(output) == MAX_DIAGNOSTIC_OUTPUT


async def test_dns_resolution(runner):
    assert await run(runner, "dns", destination="127.0.0.1") == (True, "127.0.0.1")


async def test_closed_port_is_a_failure_not_an_error(runner):
    server = await asyncio.start_server(lambda *_: None, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()

    success, output = await run(runner, "port", destination="127.0.0.1", port=port)

    assert success is False
    assert output


async def test_disk_skips_unreadable_volumes(runner, monkeypatch):
    def usage(mountpoint):
        if mountpoint == "D:\\":
            raise PermissionError("lecteur vide")
        return SimpleNamespace(free=50 * 1024**3, total=100 * 1024**3, percent=50.0)

    volumes = [SimpleNamespace(mountpoint=name) for name in ("C:\\", "D:\\")]
    monkeypatch.setattr(module.psutil, "disk_partitions", lambda all: volumes)
    monkeypatch.setattr(module.psutil, "disk_usage", usage)

    success, output = await run(runner, "disk")

    assert success is True
    assert output == "C:\\ : 50.0 Go libres sur 100.0 Go (50 % utilisés)"
