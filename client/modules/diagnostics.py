"""Exécution locale des diagnostics du catalogue partagé."""

import asyncio
import os
import shutil
import socket
import subprocess
from pathlib import PureWindowsPath

import psutil

from shared.diagnostics import (
    MAX_DIAGNOSTIC_OUTPUT,
    describe_operation,
    get_diagnostic,
    validate_parameters,
)
from shared.validators import normalize_destination, sanitize_output

IS_WINDOWS = os.name == "nt"
MAX_VOLUMES = 16
MAX_ADDRESSES = 16


class DestinationNotAllowedError(PermissionError):
    """La destination ne figure pas dans la liste définie sur ce poste."""


def _ping_command(destination):
    # Chemin complet sous Windows : un faux "ping.exe" placé dans le dossier
    # courant ne peut pas être lancé à la place du vrai.
    if IS_WINDOWS:
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        program = str(PureWindowsPath(system_root) / "System32" / "PING.EXE")
        return [program, "-n", "3", "-w", "2000", destination]

    return [shutil.which("ping") or "ping", "-c", "3", "-W", "2", destination]


def _ping(destination, timeout):
    # Liste d'arguments, sans shell : la destination reste une simple donnée.
    result = subprocess.run(
        _ping_command(destination),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="oem" if IS_WINDOWS else "utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    output = (
        result.stdout.strip()
        or result.stderr.strip()
        or f"ping n'a rien affiché (code {result.returncode})."
    )

    # Windows retourne 0 même quand un routeur répond "hôte inaccessible".
    # Seule une vraie réponse IPv4 contient "TTL=".
    success = result.returncode == 0 and (
        not IS_WINDOWS or ":" in destination or "TTL=" in output
    )
    return success, output


def _resolve(destination):
    answers = socket.getaddrinfo(destination, None, type=socket.SOCK_STREAM)
    addresses = sorted({answer[4][0] for answer in answers})

    return True, "\n".join(addresses[:MAX_ADDRESSES])


async def _connect(destination, port):
    _, writer = await asyncio.open_connection(destination, port)
    writer.close()

    try:
        await writer.wait_closed()
    except OSError:
        pass

    return True, f"{destination} accepte les connexions sur le port {port}."


def _read_disks():
    lines = []

    for partition in psutil.disk_partitions(all=False)[:MAX_VOLUMES]:
        try:
            usage = psutil.disk_usage(partition.mountpoint)
        except OSError:
            # Lecteur vide ou volume verrouillé.
            continue

        lines.append(
            f"{partition.mountpoint} : {usage.free / 1024**3:.1f} Go libres "
            f"sur {usage.total / 1024**3:.1f} Go ({usage.percent:.0f} % utilisés)"
        )

    return bool(lines), "\n".join(lines) or "Aucun volume lisible."


class DiagnosticRunner:
    """Valide puis exécute un diagnostic, dans les limites fixées localement."""

    def __init__(self, allowed_destinations):
        self.allowed_destinations = frozenset(
            normalize_destination(destination) for destination in allowed_destinations
        )

    def check(self, diagnostic_id, parameters):
        """Valide une demande reçue. Le client ne se fie pas au serveur."""

        diagnostic = get_diagnostic(diagnostic_id)
        parameters = validate_parameters(diagnostic, parameters)
        destination = parameters.get("destination")

        if destination is not None and destination not in self.allowed_destinations:
            raise DestinationNotAllowedError(
                f"Destination non autorisée sur ce poste : {destination}"
            )

        return diagnostic, parameters

    def describe(self, diagnostic, parameters):
        """Texte de consentement : l'action et toute sa portée."""

        text = (
            f"{diagnostic.description} "
            f"Demande : {describe_operation(diagnostic, parameters)}."
        )

        if "destination" in diagnostic.parameters:
            destinations = ", ".join(sorted(self.allowed_destinations))
            text += f" L'accord vaut pour ces destinations : {destinations}."

        return text

    async def run(self, diagnostic, parameters):
        """Exécute un diagnostic validé. Retourne (succès, texte)."""

        try:
            async with asyncio.timeout(diagnostic.timeout):
                success, output = await self._execute(diagnostic, parameters)

        except TimeoutError, subprocess.TimeoutExpired:
            success, output = False, f"Délai de {diagnostic.timeout} s dépassé."

        except OSError as error:
            success, output = False, f"Échec : {error}"

        return success, sanitize_output(output, MAX_DIAGNOSTIC_OUTPUT)

    @staticmethod
    async def _execute(diagnostic, parameters):
        match diagnostic.id:
            case "ping":
                return await asyncio.to_thread(
                    _ping, parameters["destination"], diagnostic.timeout
                )
            case "dns":
                return await asyncio.to_thread(_resolve, parameters["destination"])
            case "port":
                return await _connect(parameters["destination"], parameters["port"])
            case "disk":
                return await asyncio.to_thread(_read_disks)

        raise NotImplementedError(diagnostic.id)
