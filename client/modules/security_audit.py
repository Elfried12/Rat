"""Audit de sécurité local, en lecture seule.

Chaque contrôle lit un réglage précis, puis le traduit en statut. PRAS ne
modifie rien, ne demande aucun droit supplémentaire et ne lit ni compte, ni mot
de passe, ni clé. Dans le doute, le statut est « non vérifiable ».
"""

import asyncio
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import PureWindowsPath

from client.services.logger import logger
from shared.security_audit import (
    AUDIT_CHECKS,
    MAX_DETAIL_LENGTH,
    STATUS_OK,
    STATUS_RISK,
    STATUS_UNKNOWN,
)
from shared.validators import sanitize_text

IS_WINDOWS = os.name == "nt"
CHECK_TIMEOUT = 45
MAX_SIGNATURE_AGE_DAYS = 7
MAX_UPDATE_SEARCH_AGE = timedelta(days=30)

# Scripts constants : aucune donnée reçue du serveur n'y est insérée.
SCRIPTS = {
    # ActiveStore : politique réellement appliquée, stratégies de groupe incluses.
    "firewall": (
        "@(Get-NetFirewallProfile -PolicyStore ActiveStore | "
        "Select-Object Name, @{n='Enabled';e={[string]$_.Enabled}})"
    ),
    "antivirus": (
        "$s = Get-MpComputerStatus; "
        "$o = @(Get-CimInstance -Namespace root/SecurityCenter2 "
        "-ClassName AntiVirusProduct -ErrorAction SilentlyContinue | "
        "Where-Object { $_.displayName -notlike '*Defender*' } | "
        "ForEach-Object { [string]$_.displayName }); "
        "[pscustomobject]@{Mode=[string]$s.AMRunningMode; "
        "RealTime=$s.RealTimeProtectionEnabled; "
        "SignatureAge=$s.AntivirusSignatureAge; Others=$o}"
    ),
    # Online = $false : résultat déjà connu de Windows, sans accès à Internet.
    "updates": (
        "$q = (New-Object -ComObject Microsoft.Update.Session)"
        ".CreateUpdateSearcher(); $q.Online = $false; "
        "$c = $q.Search('IsInstalled=0 and IsHidden=0').Updates.Count; "
        "$d = (New-Object -ComObject Microsoft.Update.AutoUpdate)"
        ".Results.LastSearchSuccessDate; "
        "[pscustomobject]@{Count=$c; LastSearch="
        "$(if ($d) { ([datetime]$d).ToString('yyyy-MM-dd') })}"
    ),
    "uac": (
        "[pscustomobject]@{EnableLUA=(Get-ItemProperty "
        "'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System')"
        ".EnableLUA}"
    ),
    # La stratégie de groupe, si elle existe, l'emporte sur le réglage local.
    "remote_desktop": (
        "$p = (Get-ItemProperty 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows NT"
        "\\Terminal Services' -ErrorAction SilentlyContinue).fDenyTSConnections; "
        "$l = (Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control"
        "\\Terminal Server').fDenyTSConnections; "
        "[pscustomobject]@{Denied=$(if ($null -ne $p) { $p } else { $l })}"
    ),
    # Get-BitLockerVolume exige des droits administrateur. Cette propriété de
    # l'Explorateur s'en passe, mais Microsoft ne la documente pas.
    "disk_encryption": (
        "[pscustomobject]@{Protection=(New-Object -ComObject Shell.Application)"
        ".NameSpace($env:SystemDrive).Self"
        ".ExtendedProperty('System.Volume.BitLockerProtection')}"
    ),
}


def _is_integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _as_list(value):
    """Uniformise une liste PowerShell.

    Selon sa version, PowerShell écrit une liste d'un élément comme l'élément
    seul, ou une liste comme {"value": [...], "Count": n}.
    """

    if value is None:
        return []

    if isinstance(value, dict) and "value" in value:
        value = value["value"]

    return value if isinstance(value, list) else [value]


def evaluate_firewall(data):
    states = {str(profile["Name"]): profile["Enabled"] for profile in _as_list(data)}

    if not states or not set(states.values()) <= {"True", "False"}:
        return STATUS_UNKNOWN, "État des profils non reconnu."

    disabled = sorted(name for name, enabled in states.items() if enabled == "False")

    if disabled:
        return STATUS_RISK, f"Désactivé pour : {', '.join(disabled)}."

    return STATUS_OK, f"Actif pour : {', '.join(sorted(states))}."


def evaluate_antivirus(data):
    if data["Mode"] != "Normal":
        others = [str(name) for name in _as_list(data["Others"])]

        if others:
            return STATUS_UNKNOWN, (
                f"Protection confiée à : {', '.join(others)}. "
                "Son état est à vérifier dans ce logiciel."
            )

        return STATUS_RISK, "Defender n'est pas actif, aucun autre antivirus déclaré."

    if data["RealTime"] is not True:
        return STATUS_RISK, "Protection en temps réel de Defender désactivée."

    age = data["SignatureAge"]

    if not _is_integer(age):
        return STATUS_UNKNOWN, "Âge des signatures de Defender inconnu."

    if age > MAX_SIGNATURE_AGE_DAYS:
        return STATUS_RISK, f"Signatures de Defender vieilles de {age} jours."

    return STATUS_OK, f"Defender actif, signatures de {age} jour(s)."


def evaluate_updates(data, now=None):
    count = data["Count"]

    if not _is_integer(count):
        return STATUS_UNKNOWN, "Nombre de mises à jour inconnu."

    if count > 0:
        return STATUS_RISK, f"{count} mise(s) à jour en attente."

    # « Aucune mise à jour » ne vaut rien si Windows n'a pas cherché récemment.
    if not data["LastSearch"]:
        return STATUS_UNKNOWN, "Date de la dernière recherche inconnue."

    searched = datetime.fromisoformat(data["LastSearch"]).replace(tzinfo=UTC)

    if (now or datetime.now(UTC)) - searched > MAX_UPDATE_SEARCH_AGE:
        return (
            STATUS_UNKNOWN,
            f"Dernière recherche trop ancienne : {searched:%Y-%m-%d}.",
        )

    return STATUS_OK, f"Aucune en attente (recherche du {searched:%Y-%m-%d})."


def evaluate_uac(data):
    if data["EnableLUA"] == 1:
        return STATUS_OK, "Activé."

    if data["EnableLUA"] == 0:
        return STATUS_RISK, "Désactivé."

    return STATUS_UNKNOWN, "Réglage non défini."


def evaluate_remote_desktop(data):
    if data["Denied"] == 1:
        return STATUS_OK, "Désactivé."

    if data["Denied"] == 0:
        return STATUS_RISK, "Activé : le poste accepte des connexions à distance."

    return STATUS_UNKNOWN, "Réglage non défini."


def evaluate_disk_encryption(data):
    # Seules les valeurs dont le sens est établi sont interprétées.
    match data["Protection"]:
        case 1:
            return STATUS_OK, "Disque système protégé par BitLocker."
        case 2:
            return STATUS_RISK, "Disque système non chiffré."
        case 5:
            return STATUS_RISK, "Protection BitLocker suspendue."

    return STATUS_UNKNOWN, "État BitLocker non reconnu."


EVALUATORS = {
    "firewall": evaluate_firewall,
    "antivirus": evaluate_antivirus,
    "updates": evaluate_updates,
    "uac": evaluate_uac,
    "remote_desktop": evaluate_remote_desktop,
    "disk_encryption": evaluate_disk_encryption,
}


def _query(script):
    """Exécute un script constant et décode son résultat JSON."""

    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    program = (
        PureWindowsPath(system_root)
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    command = (
        "$ErrorActionPreference = 'Stop'; "
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        f"$r = $({script}); ConvertTo-Json -InputObject $r -Compress -Depth 3"
    )

    result = subprocess.run(
        [str(program), "-NoProfile", "-NonInteractive", "-Command", command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8-sig",
        errors="replace",
        timeout=CHECK_TIMEOUT,
        check=True,
    )
    return json.loads(result.stdout)


def run_check(check_id):
    """Exécute un contrôle. Une erreur donne « non vérifiable », jamais « ok »."""

    if not IS_WINDOWS:
        status, detail = STATUS_UNKNOWN, "Contrôle disponible sous Windows uniquement."
    else:
        try:
            status, detail = EVALUATORS[check_id](_query(SCRIPTS[check_id]))
        except subprocess.TimeoutExpired:
            status, detail = STATUS_UNKNOWN, "Windows n'a pas répondu à temps."
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning(
                "Audit check failed: %s (%s)", check_id, type(error).__name__
            )
            status = STATUS_UNKNOWN
            detail = "Lecture impossible : droits insuffisants ou fonction absente."
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            logger.warning("Audit check unreadable: %s (%r)", check_id, error)
            status, detail = STATUS_UNKNOWN, "Réponse de Windows non reconnue."

    return {
        "check": check_id,
        "status": status,
        "detail": sanitize_text(detail, MAX_DETAIL_LENGTH),
    }


async def run_audit():
    """Exécute tous les contrôles en parallèle et retourne le rapport."""

    return list(
        await asyncio.gather(
            *(asyncio.to_thread(run_check, check_id) for check_id in AUDIT_CHECKS)
        )
    )
