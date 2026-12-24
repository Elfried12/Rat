"""Tests de non-régression : données hostiles envoyées par un agent."""

import pytest

from server.core.server import PRASServer
from server.interface.formatter import show_network_info
from server.services.transfer_authorization import TransferAuthorization

ESCAPE = "\x1b[2K\r"


@pytest.mark.parametrize("filename", [f"evil{ESCAPE}rapport.txt", "A" * 100_000])
def test_hostile_filename_never_becomes_a_request(filename):
    manager = TransferAuthorization()

    with pytest.raises(ValueError):
        manager.create_request("AGENT_001", "SESSION_001", filename, 5, "a" * 64)

    assert manager.requests == {}


def test_system_info_is_safe_to_display():
    result = PRASServer.validate_system_info(
        {"hostname": f"PC{ESCAPE}", "processor": f"CPU{ESCAPE}"}
    )

    assert all(
        value.isprintable() for value in result.values() if isinstance(value, str)
    )


def test_network_info_is_safe_to_display(capsys):
    result = PRASServer.validate_network_info(
        {
            "hostname": f"PC{ESCAPE}",
            "interfaces": [
                {
                    "name": f"Ethernet{ESCAPE}",
                    "addresses": [
                        {
                            "type": "IPv6",
                            "address": f"fe80::1%{ESCAPE}",
                            "netmask": f"ffff::{ESCAPE}",
                        }
                    ],
                }
            ],
        }
    )

    interface = result["interfaces"][0]

    assert result["hostname"].isprintable()
    assert interface["name"].isprintable()
    assert interface["addresses"][0]["address"].isprintable()
    assert interface["addresses"][0]["netmask"].isprintable()

    show_network_info(result)
    assert "\x1b" not in capsys.readouterr().out
