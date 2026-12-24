import ipaddress
import json
import socket
import subprocess

import psutil


def get_default_interface():
    """Retourne l'index Windows de l'interface IPv4 principale."""

    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-NetRoute -AddressFamily IPv4 "
                "-DestinationPrefix '0.0.0.0/0' "
                "| Sort-Object RouteMetric "
                "| Select-Object -First 1 InterfaceIndex "
                "| ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )

        data = json.loads(result.stdout)

        if isinstance(data, dict):
            return int(data["InterfaceIndex"])

    except OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError:
        pass

    return None


def get_interface_indexes():
    """Associe les noms psutil aux index des interfaces Windows."""

    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-NetAdapter -IncludeHidden "
                "| Select-Object Name, InterfaceIndex "
                "| ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )

        data = json.loads(result.stdout)

        if isinstance(data, dict):
            data = [data]

        return {
            item["Name"]: int(item["InterfaceIndex"])
            for item in data
            if isinstance(item, dict)
            and item.get("Name") is not None
            and item.get("InterfaceIndex") is not None
        }

    except OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError:
        return {}


def get_network_info():
    """Collecte les informations réseau locales de la machine."""

    interfaces = psutil.net_if_addrs()
    interface_stats = psutil.net_if_stats()
    network_counters = psutil.net_io_counters(pernic=True)

    default_interface_index = get_default_interface()
    interface_indexes = get_interface_indexes()

    result = {
        "hostname": socket.gethostname(),
        "interfaces": [],
    }

    for interface_name, addresses in interfaces.items():
        stats = interface_stats.get(interface_name)
        counters = network_counters.get(interface_name)

        interface_data = {
            "name": interface_name,
            "is_up": stats.isup if stats else False,
            "mtu": stats.mtu if stats else None,
            "speed_mbps": stats.speed if stats else None,
            "is_primary": False,
            "has_valid_ipv4": False,
            "addresses": [],
            "bytes_sent": counters.bytes_sent if counters else 0,
            "bytes_received": counters.bytes_recv if counters else 0,
        }

        for address in addresses:
            if address.family == socket.AF_INET:
                address_type = "IPv4"

                try:
                    parsed_ip = ipaddress.ip_address(address.address)

                    if (
                        parsed_ip.version == 4
                        and not parsed_ip.is_unspecified
                        and not parsed_ip.is_loopback
                        and not parsed_ip.is_link_local
                    ):
                        interface_data["has_valid_ipv4"] = True

                except ValueError:
                    pass

            elif address.family == socket.AF_INET6:
                address_type = "IPv6"

            elif address.family == psutil.AF_LINK:
                address_type = "MAC"

            else:
                continue

            interface_data["addresses"].append(
                {
                    "type": address_type,
                    "address": address.address,
                    "netmask": address.netmask,
                }
            )

        interface_index = interface_indexes.get(interface_name)

        if (
            stats
            and stats.isup
            and default_interface_index is not None
            and interface_index == default_interface_index
        ):
            interface_data["is_primary"] = True

        result["interfaces"].append(interface_data)

    return result
