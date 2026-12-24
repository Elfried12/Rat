from server.services.audit_logger import display
from shared.security_audit import (
    AUDIT_CHECKS,
    STATUS_OK,
    STATUS_RISK,
    STATUS_UNKNOWN,
)

STATUS_LABELS = {
    STATUS_OK: "[ OK ]",
    STATUS_RISK: "[RISQUE]",
    STATUS_UNKNOWN: "[  ?  ]",
}


def show_banner():
    display("\n" + "=" * 45)
    display("       PRAS - REMOTE ADMINISTRATION")
    display("=" * 45)


def show_help():
    display("""
Commandes disponibles :

  help                 Afficher cette aide
  sessions             Lister les agents connectés
  interact <agent_id>  Sélectionner une session
  info                 Afficher les informations de session
  network [motif]      Consulter le réseau, avec l'accord de l'utilisateur
  diagnostics          Lister les diagnostics disponibles
  run <diag.> [param.] Lancer un diagnostic, avec l'accord de l'utilisateur
  audit                Auditer la sécurité, avec l'accord de l'utilisateur
  screenshot [motif]   Demander une capture, que l'utilisateur voit avant envoi
  photo [motif]        Demander une photo, que l'utilisateur voit avant envoi
  search <critères>    Chercher des fichiers, avec l'accord de l'utilisateur
                       ex. search nom=rapport ext=pdf max=5mo
  files                Lister les fichiers du dossier d'envoi
  push <fichier>       Envoyer un fichier, avec l'accord de l'utilisateur
  cancel               Annuler l'envoi en cours
  back                 Revenir au menu principal

  requests             Afficher les demandes de transfert
  approve <request_id> Approuver une demande
  deny <request_id>    Refuser une demande

  permissions          Afficher les permissions actives
  revoke <permission_id> Révoquer une permission

  exit                 Arrêter le serveur
""")


def show_sessions(sessions):
    display("\n========== CONNECTED AGENTS ==========")

    if not sessions:
        display("[!] No agents connected.")
        return

    for agent_id, session in sessions.items():
        hostname = session.system_info.get("hostname", "Unknown")
        operating_system = session.system_info.get("platform", "Unknown")

        display(f"\n[+] Agent ID : {agent_id}")
        display(f"    Hostname : {hostname}")
        display(f"    OS       : {operating_system}")
        display(f"    Address  : {session.address}")
        display(f"    Status   : {session.status}")
        display(f"    Connected: {session.connected_at}")
        display(f"    Last seen: {session.last_seen}")

    display("\n======================================")


def show_audit_report(checks):
    display("\n========== AUDIT DE SÉCURITÉ ==========")

    for entry in checks:
        check = AUDIT_CHECKS[entry["check"]]

        display(f"\n{STATUS_LABELS[entry['status']]:<8} {check.title}")
        display(f"         {entry['detail']}")

        if entry["status"] == STATUS_RISK:
            display(f"         Conseil : {check.recommendation}")

    statuses = [entry["status"] for entry in checks]
    display(
        f"\n{statuses.count(STATUS_RISK)} risque(s), "
        f"{statuses.count(STATUS_OK)} contrôle(s) satisfaisant(s), "
        f"{statuses.count(STATUS_UNKNOWN)} non vérifiable(s)."
    )
    display("=======================================")


def show_search_results(results, incomplete):
    if not results:
        display("[*] Aucun fichier trouvé.")

    for result in results:
        size = format_bytes(result["size"])
        display(f"  {result['modified']}  {size:>12}  {result['path']}")

    if incomplete:
        display("[!] Recherche incomplète : limite atteinte. Précisez les critères.")


def show_outgoing_files(root, files):
    display(f"\nDossier d'envoi : {root}")

    if not files:
        display("[*] Aucun fichier. Déposez-y ceux que vous voulez envoyer.")

    for name, size in files:
        display(f"  {name} ({format_bytes(size)})")


def show_diagnostics(diagnostics):
    display("\n========== DIAGNOSTICS ==========")

    for diagnostic in diagnostics:
        display(f"\nrun {diagnostic.usage}")
        display(f"  {diagnostic.description}")
        display(f"  Permission : {diagnostic.permission}")
        display(f"  Durée max. : {diagnostic.timeout} s")

    display("\nLes destinations autorisées sont fixées sur chaque poste client.")
    display("=================================")


def show_permissions(permissions):
    """Affiche des couples (octroi, durée restante en secondes)."""

    display("\n========== ACTIVE PERMISSIONS ==========")

    if not permissions:
        display("[*] Aucune permission active.")

    for grant, remaining in permissions:
        usage = "unique" if grant.single_use else "réutilisable"

        display(f"\nPermission ID : {grant.grant_id}")
        display(f"Agent         : {grant.agent_id}")
        display(f"Session       : {grant.session_id}")
        display(f"Permission    : {grant.permission}")
        display(f"Opération     : {grant.operation_id or '-'}")
        display(f"Usage         : {usage}")
        display(f"Expire dans   : {remaining:.0f} s")

    display("\n========================================")


def format_bytes(value):
    """Convertit un nombre d'octets en unité lisible."""

    try:
        value = float(value)
    except TypeError, ValueError:
        return "Unknown"

    units = ["B", "KB", "MB", "GB", "TB"]

    for unit in units:
        if value < 1024 or unit == "TB":
            return f"{value:.2f} {unit}"
        value /= 1024

    return f"{value:.2f} TB"


def show_network_info(network_info):
    display("\n========== NETWORK INFORMATION ==========")

    if not isinstance(network_info, dict):
        display("[!] Network information unavailable.")
        return

    interfaces = network_info.get("interfaces", [])

    if not interfaces:
        display("[!] No network interfaces available.")
        return

    for interface in interfaces:
        if not isinstance(interface, dict):
            continue

        name = interface.get("name", "Unknown")
        status = "Active" if interface.get("is_up") else "Inactive"

        display(f"\nInterface         : {name}")
        primary = interface.get("is_primary", False)
        valid_ipv4 = interface.get("has_valid_ipv4", False)

        display(f"Primary           : {'Yes' if primary else 'No'}")
        display(f"Valid IPv4        : {'Yes' if valid_ipv4 else 'No'}")
        display(f"Status            : {status}")
        display(f"Speed             : {interface.get('speed_mbps', 'Unknown')} Mbps")
        display(f"MTU               : {interface.get('mtu', 'Unknown')}")

        display("\nAddresses:")

        addresses = interface.get("addresses", [])

        if addresses:
            for address in addresses:
                if not isinstance(address, dict):
                    continue

                address_type = address.get("type", "Unknown")
                address_value = address.get("address", "Unknown")

                display(f"  {address_type:<8}: {address_value}")
        else:
            display("  No addresses available.")

        display("\nTraffic counters:")
        display(f"  Sent             : {format_bytes(interface.get('bytes_sent', 0))}")
        display(
            f"  Received         : {format_bytes(interface.get('bytes_received', 0))}"
        )

    display("\n==========================================")


def show_agent_info(session):
    info = session.system_info or {}

    display("\n========== AGENT INFORMATION ==========")

    display(f"Agent ID          : {session.agent_id}")
    display(f"Hostname          : {info.get('hostname', 'Unknown')}")
    display(f"Operating System  : {info.get('platform', 'Unknown')}")
    display(f"OS Version        : {info.get('platform_version', 'Unknown')}")
    display(f"Architecture      : {info.get('architecture', 'Unknown')}")

    display("\n---------- PROCESSOR ----------")
    display(f"Processor         : {info.get('processor', 'Unknown')}")
    display(f"Physical cores    : {info.get('cpu_cores', 'Unknown')}")
    display(f"Logical processors: {info.get('logical_processors', 'Unknown')}")

    display("\n---------- MEMORY ----------")
    display(f"Total RAM         : {info.get('ram_total_gb', 'Unknown')} GB")
    display(f"Available RAM     : {info.get('ram_available_gb', 'Unknown')} GB")

    display("\n---------- STORAGE ----------")
    display(f"Total disk        : {info.get('disk_total_gb', 'Unknown')} GB")
    display(f"Free disk         : {info.get('disk_free_gb', 'Unknown')} GB")

    if session.network_info_at:
        display(f"\nRéseau consulté le : {session.network_info_at}")
        show_network_info(session.network_info)
    else:
        display("\n[*] Réseau non consulté. Utilisez la commande 'network'.")

    display("\n---------- CONNECTION ----------")
    display(f"IP Address        : {session.address}")
    display(f"Connected at      : {session.connected_at}")
    display(f"Last seen         : {session.last_seen}")
    display(f"Status            : {session.status}")

    display("=======================================")
