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
    print("\n" + "=" * 45)
    print("       PRAS - REMOTE ADMINISTRATION")
    print("=" * 45)


def show_help():
    print("""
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
    print("\n========== CONNECTED AGENTS ==========")

    if not sessions:
        print("[!] No agents connected.")
        return

    for agent_id, session in sessions.items():
        hostname = session.system_info.get("hostname", "Unknown")
        operating_system = session.system_info.get("platform", "Unknown")

        print(f"\n[+] Agent ID : {agent_id}")
        print(f"    Hostname : {hostname}")
        print(f"    OS       : {operating_system}")
        print(f"    Address  : {session.address}")
        print(f"    Status   : {session.status}")
        print(f"    Connected: {session.connected_at}")
        print(f"    Last seen: {session.last_seen}")

    print("\n======================================")


def show_audit_report(checks):
    print("\n========== AUDIT DE SÉCURITÉ ==========")

    for entry in checks:
        check = AUDIT_CHECKS[entry["check"]]

        print(f"\n{STATUS_LABELS[entry['status']]:<8} {check.title}")
        print(f"         {entry['detail']}")

        if entry["status"] == STATUS_RISK:
            print(f"         Conseil : {check.recommendation}")

    statuses = [entry["status"] for entry in checks]
    print(
        f"\n{statuses.count(STATUS_RISK)} risque(s), "
        f"{statuses.count(STATUS_OK)} contrôle(s) satisfaisant(s), "
        f"{statuses.count(STATUS_UNKNOWN)} non vérifiable(s)."
    )
    print("=======================================")


def show_search_results(results, incomplete):
    if not results:
        print("[*] Aucun fichier trouvé.")

    for result in results:
        size = format_bytes(result["size"])
        print(f"  {result['modified']}  {size:>12}  {result['path']}")

    if incomplete:
        print("[!] Recherche incomplète : limite atteinte. Précisez les critères.")


def show_outgoing_files(root, files):
    print(f"\nDossier d'envoi : {root}")

    if not files:
        print("[*] Aucun fichier. Déposez-y ceux que vous voulez envoyer.")

    for name, size in files:
        print(f"  {name} ({format_bytes(size)})")


def show_diagnostics(diagnostics):
    print("\n========== DIAGNOSTICS ==========")

    for diagnostic in diagnostics:
        print(f"\nrun {diagnostic.usage}")
        print(f"  {diagnostic.description}")
        print(f"  Permission : {diagnostic.permission}")
        print(f"  Durée max. : {diagnostic.timeout} s")

    print("\nLes destinations autorisées sont fixées sur chaque poste client.")
    print("=================================")


def show_permissions(permissions):
    """Affiche des couples (octroi, durée restante en secondes)."""

    print("\n========== ACTIVE PERMISSIONS ==========")

    if not permissions:
        print("[*] Aucune permission active.")

    for grant, remaining in permissions:
        usage = "unique" if grant.single_use else "réutilisable"

        print(f"\nPermission ID : {grant.grant_id}")
        print(f"Agent         : {grant.agent_id}")
        print(f"Session       : {grant.session_id}")
        print(f"Permission    : {grant.permission}")
        print(f"Opération     : {grant.operation_id or '-'}")
        print(f"Usage         : {usage}")
        print(f"Expire dans   : {remaining:.0f} s")

    print("\n========================================")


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
    print("\n========== NETWORK INFORMATION ==========")

    if not isinstance(network_info, dict):
        print("[!] Network information unavailable.")
        return

    interfaces = network_info.get("interfaces", [])

    if not interfaces:
        print("[!] No network interfaces available.")
        return

    for interface in interfaces:
        if not isinstance(interface, dict):
            continue

        name = interface.get("name", "Unknown")
        status = "Active" if interface.get("is_up") else "Inactive"

        print(f"\nInterface         : {name}")
        primary = interface.get("is_primary", False)
        valid_ipv4 = interface.get("has_valid_ipv4", False)

        print(f"Primary           : {'Yes' if primary else 'No'}")
        print(f"Valid IPv4        : {'Yes' if valid_ipv4 else 'No'}")
        print(f"Status            : {status}")
        print(f"Speed             : {interface.get('speed_mbps', 'Unknown')} Mbps")
        print(f"MTU               : {interface.get('mtu', 'Unknown')}")

        print("\nAddresses:")

        addresses = interface.get("addresses", [])

        if addresses:
            for address in addresses:
                if not isinstance(address, dict):
                    continue

                address_type = address.get("type", "Unknown")
                address_value = address.get("address", "Unknown")

                print(f"  {address_type:<8}: {address_value}")
        else:
            print("  No addresses available.")

        print("\nTraffic counters:")
        print(f"  Sent             : {format_bytes(interface.get('bytes_sent', 0))}")
        print(
            f"  Received         : {format_bytes(interface.get('bytes_received', 0))}"
        )

    print("\n==========================================")


def show_agent_info(session):
    info = session.system_info or {}

    print("\n========== AGENT INFORMATION ==========")

    print(f"Agent ID          : {session.agent_id}")
    print(f"Hostname          : {info.get('hostname', 'Unknown')}")
    print(f"Operating System  : {info.get('platform', 'Unknown')}")
    print(f"OS Version        : {info.get('platform_version', 'Unknown')}")
    print(f"Architecture      : {info.get('architecture', 'Unknown')}")

    print("\n---------- PROCESSOR ----------")
    print(f"Processor         : {info.get('processor', 'Unknown')}")
    print(f"Physical cores    : {info.get('cpu_cores', 'Unknown')}")
    print(f"Logical processors: {info.get('logical_processors', 'Unknown')}")

    print("\n---------- MEMORY ----------")
    print(f"Total RAM         : {info.get('ram_total_gb', 'Unknown')} GB")
    print(f"Available RAM     : {info.get('ram_available_gb', 'Unknown')} GB")

    print("\n---------- STORAGE ----------")
    print(f"Total disk        : {info.get('disk_total_gb', 'Unknown')} GB")
    print(f"Free disk         : {info.get('disk_free_gb', 'Unknown')} GB")

    if session.network_info_at:
        print(f"\nRéseau consulté le : {session.network_info_at}")
        show_network_info(session.network_info)
    else:
        print("\n[*] Réseau non consulté. Utilisez la commande 'network'.")

    print("\n---------- CONNECTION ----------")
    print(f"IP Address        : {session.address}")
    print(f"Connected at      : {session.connected_at}")
    print(f"Last seen         : {session.last_seen}")
    print(f"Status            : {session.status}")

    print("=======================================")
