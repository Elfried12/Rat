"""Contenu d'un audit de sécurité, commun au client et au serveur."""

from dataclasses import dataclass

from shared.validators import sanitize_text

STATUS_OK = "ok"
STATUS_RISK = "risk"
STATUS_UNKNOWN = "unknown"
STATUSES = frozenset({STATUS_OK, STATUS_RISK, STATUS_UNKNOWN})

MAX_DETAIL_LENGTH = 300


@dataclass(frozen=True)
class AuditCheck:
    id: str
    title: str
    recommendation: str


AUDIT_CHECKS = {
    check.id: check
    for check in (
        AuditCheck(
            "firewall",
            "Pare-feu Windows",
            "Activer le pare-feu pour tous les profils réseau.",
        ),
        AuditCheck(
            "antivirus",
            "Antivirus",
            "Activer la protection en temps réel et mettre à jour les signatures.",
        ),
        AuditCheck(
            "updates",
            "Mises à jour Windows",
            "Installer les mises à jour en attente.",
        ),
        AuditCheck(
            "uac",
            "Contrôle de compte d'utilisateur (UAC)",
            "Réactiver le contrôle de compte d'utilisateur.",
        ),
        AuditCheck(
            "remote_desktop",
            "Bureau à distance",
            "Désactiver le Bureau à distance s'il n'est pas nécessaire.",
        ),
        AuditCheck(
            "disk_encryption",
            "Chiffrement du disque système",
            "Activer BitLocker ou le chiffrement de l'appareil.",
        ),
    )
}


def validate_report(report: object) -> list[dict]:
    """Valide un rapport reçu, ou lève ValueError.

    Chaque contrôle du catalogue doit y figurer une fois. Tout champ inconnu
    est écarté : un agent ne peut rien faire enregistrer d'autre.
    """

    if not isinstance(report, list) or len(report) != len(AUDIT_CHECKS):
        raise ValueError("Rapport d'audit invalide.")

    entries = {}

    for entry in report:
        if not isinstance(entry, dict):
            raise ValueError("Rapport d'audit invalide.")

        check_id = entry.get("check")
        status = entry.get("status")

        if (
            not isinstance(check_id, str)
            or check_id not in AUDIT_CHECKS
            or check_id in entries
            or not isinstance(status, str)
            or status not in STATUSES
        ):
            raise ValueError("Rapport d'audit invalide.")

        entries[check_id] = {
            "check": check_id,
            "status": status,
            "detail": sanitize_text(entry.get("detail"), MAX_DETAIL_LENGTH),
        }

    return [entries[check_id] for check_id in AUDIT_CHECKS]
