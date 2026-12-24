"""Recherche de fichiers limitée aux dossiers autorisés sur ce poste.

Seuls des noms, tailles et dates sont retournés. Aucun fichier n'est ouvert.
"""

import os
import time
from datetime import date, datetime
from datetime import time as day_time
from pathlib import Path

from shared.file_search import (
    MAX_SEARCH_RESULTS,
    describe_criteria,
    validate_criteria,
)
from shared.validators import sanitize_text

MAX_DEPTH = 10
MAX_ENTRIES = 50_000
MAX_DURATION = 20
MAX_PATH_LENGTH = 300

# Dossiers jamais parcourus, où qu'ils se trouvent. Les dossiers et fichiers
# dont le nom commence par "." (.ssh, .aws, .git, .env...) le sont aussi.
SENSITIVE_DIRECTORIES = frozenset(
    {
        "$recycle.bin",
        "appdata",
        "certificates",
        "program files",
        "program files (x86)",
        "programdata",
        "system volume information",
        "windows",
    }
)

# Clés, certificats privés et coffres de mots de passe : même leur nom est tu.
SENSITIVE_EXTENSIONS = frozenset(
    {".jks", ".kdb", ".kdbx", ".key", ".p12", ".pem", ".pfx", ".ppk"}
)


class FileSearcher:
    def __init__(self, directories, clock=time.monotonic):
        self._clock = clock
        roots = {self._validate_root(directory) for directory in directories}

        # Un dossier contenu dans un autre produirait des doublons.
        self.roots = sorted(
            root for root in roots if not any(p in roots for p in root.parents)
        )

    @staticmethod
    def _validate_root(directory):
        root = Path(directory).resolve()

        if not root.is_dir():
            raise ValueError(f"Dossier de recherche introuvable : {directory}")

        if root.parent == root:
            raise ValueError(f"Un disque entier ne peut pas être cherché : {root}")

        if root.name.startswith(".") or any(
            part.lower() in SENSITIVE_DIRECTORIES for part in root.parts
        ):
            raise ValueError(f"Dossier de recherche sensible : {root}")

        return root

    def check(self, criteria):
        """Valide des critères reçus. Le client ne se fie pas au serveur."""

        return validate_criteria(criteria)

    def describe(self, criteria):
        """Texte de consentement : l'action et toute sa portée."""

        directories = ", ".join(str(root) for root in self.roots)

        return (
            f"Chercher des fichiers. Demande : {describe_criteria(criteria)}. "
            f"L'accord vaut pour toute recherche dans : {directories}. "
            "Les noms, tailles et dates seront transmis, jamais le contenu."
        )

    def search(self, criteria):
        """Retourne (résultats, incomplet)."""

        deadline = self._clock() + MAX_DURATION
        matches = self._build_filter(criteria)
        results = []
        entries_seen = 0
        incomplete = False

        pending = [(root, 0) for root in reversed(self.roots)]

        while pending:
            directory, depth = pending.pop()

            for entry in self._list(directory):
                entries_seen += 1

                if entries_seen > MAX_ENTRIES or self._clock() >= deadline:
                    return results, True

                if entry.name.startswith("."):
                    continue

                try:
                    # Un lien ou une jonction pourrait mener hors du dossier.
                    if entry.is_symlink() or entry.is_junction():
                        continue

                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() in SENSITIVE_DIRECTORIES:
                            continue
                        if depth < MAX_DEPTH:
                            pending.append((Path(entry.path), depth + 1))
                        else:
                            incomplete = True
                        continue

                    if not entry.is_file(follow_symlinks=False):
                        continue

                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue

                if not matches(entry.name, info):
                    continue

                if len(results) == MAX_SEARCH_RESULTS:
                    return results, True

                results.append(
                    {
                        "path": self._display_path(entry.path),
                        "size": info.st_size,
                        "modified": self._display_date(info.st_mtime),
                    }
                )

        return results, incomplete

    @staticmethod
    def _list(directory):
        try:
            with os.scandir(directory) as entries:
                return sorted(entries, key=lambda entry: entry.name.lower())
        except OSError:
            # Dossier supprimé entre-temps ou accès refusé.
            return []

    def _display_path(self, path):
        """Chemin relatif au dossier autorisé, sans révéler le reste du disque."""

        path = Path(path)
        root = next(root for root in self.roots if path.is_relative_to(root))
        relative = Path(root.name) / path.relative_to(root)

        return sanitize_text(relative.as_posix(), MAX_PATH_LENGTH)

    @staticmethod
    def _display_date(timestamp):
        try:
            moment = datetime.fromtimestamp(timestamp)
        except OSError, OverflowError, ValueError:
            return "date inconnue"

        return moment.isoformat(sep=" ", timespec="minutes")

    @staticmethod
    def _build_filter(criteria):
        name = criteria.get("name", "").lower()
        extension = criteria.get("extension")
        min_size = criteria.get("min_size", 0)
        max_size = criteria.get("max_size", float("inf"))

        def timestamp(key, default):
            if key not in criteria:
                return default
            midnight = datetime.combine(date.fromisoformat(criteria[key]), day_time.min)
            return midnight.timestamp()

        after = timestamp("modified_after", float("-inf"))
        before = timestamp("modified_before", float("inf"))

        def matches(filename, info):
            suffix = os.path.splitext(filename)[1].lower()

            return (
                suffix not in SENSITIVE_EXTENSIONS
                and name in filename.lower()
                and (extension is None or suffix == f".{extension}")
                and min_size <= info.st_size <= max_size
                and after <= info.st_mtime < before
            )

        return matches
