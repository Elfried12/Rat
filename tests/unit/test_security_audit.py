import json
import subprocess
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from client.modules import security_audit as module
from client.services import consent_manager
from client.services.consent_manager import LocalConsentManager
from server.interface.formatter import show_audit_report
from server.services import permission_manager
from server.services.audit_reports import AuditReportStore
from shared.security_audit import AUDIT_CHECKS, validate_report

NOW = datetime(2026, 12, 24, tzinfo=UTC)


def profiles(**states):
    return [{"Name": name, "Enabled": state} for name, state in states.items()]


def antivirus(mode="Normal", real_time=True, age=1, others=()):
    return {
        "Mode": mode,
        "RealTime": real_time,
        "SignatureAge": age,
        "Others": list(others),
    }


def valid_report(**overrides):
    return [
        {"check": check_id, "status": "ok", "detail": "Activé."} | overrides
        for check_id in AUDIT_CHECKS
    ]


# --- Interprétation


def test_every_check_is_implemented():
    assert set(AUDIT_CHECKS) == set(module.SCRIPTS) == set(module.EVALUATORS)


@pytest.mark.parametrize(
    ("check_id", "data", "expected"),
    [
        ("firewall", profiles(Domain="True", Public="True"), "ok"),
        ("firewall", profiles(Domain="True", Public="False"), "risk"),
        ("firewall", profiles(Public="NotConfigured"), "unknown"),
        ("firewall", {"Name": "Public", "Enabled": "False"}, "risk"),
        ("firewall", {"value": profiles(Public="True"), "Count": 1}, "ok"),
        ("firewall", [], "unknown"),
        ("firewall", None, "unknown"),
        ("antivirus", antivirus(), "ok"),
        ("antivirus", antivirus(age=7), "ok"),
        ("antivirus", antivirus(age=8), "risk"),
        ("antivirus", antivirus(age=None), "unknown"),
        ("antivirus", antivirus(real_time=False), "risk"),
        ("antivirus", antivirus("Not running", False), "risk"),
        ("antivirus", antivirus("Not running", False, others=["Avast"]), "unknown"),
        ("uac", {"EnableLUA": 1}, "ok"),
        ("uac", {"EnableLUA": 0}, "risk"),
        ("uac", {"EnableLUA": None}, "unknown"),
        ("remote_desktop", {"Denied": 1}, "ok"),
        ("remote_desktop", {"Denied": 0}, "risk"),
        ("remote_desktop", {"Denied": None}, "unknown"),
        ("disk_encryption", {"Protection": 1}, "ok"),
        ("disk_encryption", {"Protection": 2}, "risk"),
        ("disk_encryption", {"Protection": 5}, "risk"),
        ("disk_encryption", {"Protection": 0}, "unknown"),
        ("disk_encryption", {"Protection": None}, "unknown"),
    ],
)
def test_evaluation(check_id, data, expected):
    assert module.EVALUATORS[check_id](data)[0] == expected


@pytest.mark.parametrize(
    ("count", "last_search", "expected"),
    [
        (2, "2026-12-24", "risk"),
        (0, "2026-12-20", "ok"),
        (0, "2026-10-01", "unknown"),
        (0, None, "unknown"),
        (None, "2026-12-24", "unknown"),
    ],
)
def test_updates_evaluation(count, last_search, expected):
    data = {"Count": count, "LastSearch": last_search}

    assert module.evaluate_updates(data, now=NOW)[0] == expected


# --- Exécution


@pytest.fixture
def powershell(monkeypatch):
    """Remplace PowerShell par une réponse choisie."""

    calls = []

    def install(output=None, error=None):
        def run(command, **options):
            calls.append((command, options))
            if error:
                raise error
            return SimpleNamespace(stdout=output)

        monkeypatch.setattr(module, "IS_WINDOWS", True)
        monkeypatch.setattr(module.subprocess, "run", run)
        return calls

    return install


def test_check_reads_powershell_output(powershell):
    calls = powershell(json.dumps({"EnableLUA": 0}))

    assert module.run_check("uac") == {
        "check": "uac",
        "status": "risk",
        "detail": "Désactivé.",
    }

    command, options = calls[0]
    assert command[0].lower().endswith(r"\v1.0\powershell.exe")
    assert not options.get("shell")


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(),
        subprocess.CalledProcessError(1, "powershell"),
        subprocess.TimeoutExpired("powershell", 45),
    ],
)
def test_failed_check_is_never_ok(powershell, error):
    powershell(error=error)

    assert module.run_check("uac")["status"] == "unknown"


@pytest.mark.parametrize("output", ["", "texte", "null", "[]", "42", "{}"])
@pytest.mark.parametrize("check_id", list(AUDIT_CHECKS))
def test_unexpected_output_is_never_ok(powershell, check_id, output):
    powershell(output)

    assert module.run_check(check_id)["status"] == "unknown"


async def test_audit_outside_windows_is_a_valid_report(monkeypatch):
    monkeypatch.setattr(module, "IS_WINDOWS", False)

    report = await module.run_audit()

    assert validate_report(report) == report
    assert {entry["status"] for entry in report} == {"unknown"}


def test_scripts_only_read():
    """Garde-fou : aucun verbe PowerShell qui modifie le système."""

    scripts = " ".join(module.SCRIPTS.values()).lower()

    for verb in ("set-", "remove-", "enable-", "disable-", "invoke-", "start-", "add-"):
        assert verb not in scripts


# --- Validation côté serveur


@pytest.mark.parametrize(
    "report",
    [
        None,
        {},
        [],
        valid_report()[:-1],
        [*valid_report()[:-1], valid_report()[0]],
        valid_report(status="parfait"),
        valid_report(status=None),
        valid_report(check="inconnu"),
        valid_report(check=["uac"]),
        ["texte"] * len(AUDIT_CHECKS),
    ],
)
def test_invalid_report_is_rejected(report):
    with pytest.raises(ValueError):
        validate_report(report)


def test_report_is_cleaned(capsys):
    report = validate_report(
        valid_report(status="risk", detail="a\x1b[2J" + "x" * 500, password="secret")
    )

    assert all(set(entry) == {"check", "status", "detail"} for entry in report)
    assert all(len(entry["detail"]) == 300 for entry in report)

    show_audit_report(report)
    output = capsys.readouterr().out
    assert "\x1b" not in output
    assert "6 risque(s)" in output


# --- Conservation


@pytest.fixture
def session():
    return SimpleNamespace(
        agent_id="AGENT_001", session_id="S1", system_info={"hostname": "PC-LAB"}
    )


def test_report_is_saved_as_json(tmp_path, session):
    path = AuditReportStore(tmp_path).save(session, valid_report())
    content = json.loads(path.read_text(encoding="utf-8"))

    assert content["hostname"] == "PC-LAB"
    assert content["checks"] == valid_report()
    assert datetime.fromisoformat(content["created_at"]).tzinfo is not None


def test_only_recent_reports_are_kept_per_agent(tmp_path, session):
    store = AuditReportStore(tmp_path, keep=2)
    other = SimpleNamespace(**{**vars(session), "agent_id": "AGENT_002"})

    kept_for_other = store.save(other, valid_report())
    saved = [store.save(session, valid_report()) for _ in range(4)]

    remaining = sorted((tmp_path / "AGENT_001").iterdir())
    assert len(remaining) == 2
    assert saved[-1] in remaining
    assert kept_for_other.exists()


def test_report_cannot_leave_its_directory(tmp_path, session):
    session.agent_id = "../ailleurs"

    with pytest.raises(ValueError):
        AuditReportStore(tmp_path / "audits").save(session, valid_report())


# --- Consentement


def test_client_and_server_agree_on_single_use():
    assert (
        consent_manager.SINGLE_USE_PERMISSIONS
        <= permission_manager.SINGLE_USE_PERMISSIONS
    )


@pytest.mark.parametrize("operation_id", [None, "", "a b", ["x"]])
def test_audit_requires_a_valid_operation(operation_id):
    with pytest.raises(ValueError):
        LocalConsentManager().add_request(
            {
                "request_id": "REQ_1",
                "permission": "security.audit",
                "operation_id": operation_id,
            }
        )
