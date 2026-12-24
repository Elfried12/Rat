"""Catalogue fermé des diagnostics PRAS.

Le client et le serveur lisent ce même catalogue. Un diagnostic absent d'ici
n'existe pas : aucun texte reçu n'est jamais interprété comme une commande.
"""

from dataclasses import dataclass

from shared.validators import normalize_destination

MAX_DIAGNOSTIC_OUTPUT = 4096


@dataclass(frozen=True)
class Diagnostic:
    id: str
    description: str
    permission: str
    parameters: tuple[str, ...]
    # Durée maximale d'exécution sur le client, en secondes.
    timeout: int

    @property
    def usage(self):
        return " ".join([self.id, *(f"<{name}>" for name in self.parameters)])


DIAGNOSTICS = {
    diagnostic.id: diagnostic
    for diagnostic in (
        Diagnostic(
            id="ping",
            description="Vérifier qu'une machine répond (3 échos ICMP).",
            permission="diagnostics.ping",
            parameters=("destination",),
            timeout=15,
        ),
        Diagnostic(
            id="dns",
            description="Résoudre le nom d'une machine en adresses IP.",
            permission="diagnostics.command",
            parameters=("destination",),
            timeout=10,
        ),
        Diagnostic(
            id="port",
            description="Vérifier qu'un service accepte les connexions TCP.",
            permission="diagnostics.command",
            parameters=("destination", "port"),
            timeout=5,
        ),
        Diagnostic(
            id="disk",
            description="Lire l'espace total et libre de chaque volume.",
            permission="diagnostics.command",
            parameters=(),
            timeout=10,
        ),
    )
}


def get_diagnostic(diagnostic_id: object) -> Diagnostic:
    diagnostic = (
        DIAGNOSTICS.get(diagnostic_id) if isinstance(diagnostic_id, str) else None
    )

    if diagnostic is None:
        raise ValueError("Diagnostic inconnu.")

    return diagnostic


def validate_parameters(diagnostic: Diagnostic, parameters: object) -> dict:
    """Retourne les paramètres normalisés, ou lève ValueError."""

    if not isinstance(parameters, dict) or set(parameters) != set(
        diagnostic.parameters
    ):
        raise ValueError(f"Usage : run {diagnostic.usage}")

    result = {}

    if "destination" in parameters:
        result["destination"] = normalize_destination(parameters["destination"])

    if "port" in parameters:
        port = parameters["port"]

        if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
            raise ValueError("Port invalide : entier de 1 à 65535 attendu.")

        result["port"] = port

    return result


def parse_arguments(diagnostic: Diagnostic, arguments: list[str]) -> dict:
    """Convertit les arguments de la console en paramètres validés."""

    if len(arguments) != len(diagnostic.parameters):
        raise ValueError(f"Usage : run {diagnostic.usage}")

    parameters: dict = dict(zip(diagnostic.parameters, arguments, strict=True))

    if "port" in parameters:
        port = parameters["port"]
        parameters["port"] = int(port) if port.isascii() and port.isdigit() else None

    return validate_parameters(diagnostic, parameters)


def describe_operation(diagnostic: Diagnostic, parameters: dict) -> str:
    """Forme lisible et complète d'une opération, par exemple "port pras 443"."""

    return " ".join(
        [diagnostic.id, *(str(parameters[name]) for name in diagnostic.parameters)]
    )
