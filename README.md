# RAT — Plateforme de Supervision et d'Administration

## 1. Présentation du projet

PRAS est une application de supervision et d'administration informatique reposant sur une architecture client-serveur développée en Python.

Le projet a pour objectif de permettre à un opérateur d'administrer des agents autorisés dans un environnement de laboratoire, avec une communication sécurisée et une gestion contrôlée des échanges de fichiers.

Les fonctionnalités sont conçues pour fonctionner dans un cadre transparent, avec authentification, consentement explicite et journalisation des opérations.

## 2. Fonctionnalités principales

- Communication entre un serveur et plusieurs clients.
- Connexion sécurisée par TLS.
- Authentification des agents.
- Gestion des sessions et des connexions.
- Surveillance de l'état des connexions par heartbeat.
- Collecte d'informations système à la connexion.
- Consultation du réseau à la demande, après accord de l'utilisateur local.
- Diagnostics prédéfinis avec accord local (voir `docs/diagnostics.md`).
- Recherche de fichiers dans des dossiers autorisés (voir `docs/search.md`).
- Audit de sécurité en lecture seule des postes Windows (voir `docs/security_audit.md`).
- Capture d'écran ou photo par webcam ponctuelle, montrée à l'utilisateur avant envoi (voir `docs/multimedia.md`).
- Transfert de fichiers dans les deux sens, avec demande et validation explicites (voir `docs/transfers.md`).
- Vérification de l'intégrité des fichiers avec SHA-256.
- Annulation et gestion des erreurs de transfert.
- Journalisation des événements côté serveur et client.
- Console opérateur en texte et interface web optionnelle (voir `docs/web.md`).

## 3. Technologies utilisées

| Technologie | Utilisation |
|---|---|
| Python 3.14 | Langage principal |
| asyncio | Communication asynchrone |
| TLS / cryptography | Sécurisation des communications |
| psutil | Informations système et réseau |
| aiohttp | Interface web de l'opérateur |
| Docker | Déploiement en conteneur |
| Pillow | Capture d'écran et images |
| OpenCV | Photo par webcam |
| Poetry | Gestion des dépendances |
| pytest | Tests unitaires |
| pytest-asyncio | Tests asynchrones |
| pytest-cov | Mesure de couverture |
| Ruff | Analyse et formatage du code |
| pre-commit | Contrôles automatiques avant commit |

## 4. Architecture du projet

```text
PRAS/
├── client/
│   ├── config/
│   ├── core/
│   ├── modules/
│   └── services/
│
├── server/
│   ├── config/
│   ├── core/
│   ├── interface/
│   └── services/
│
├── shared/
│   ├── constants.py
│   ├── encryption.py
│   ├── logging_config.py
│   ├── protocol.py
│   └── validators.py
│
├── tests/
│   ├── e2e/
│   ├── integration/
│   ├── unit/
│   ├── test_client.py
│   ├── test_protocol.py
│   ├── test_security.py
│   ├── test_server.py
│   └── test_sessions.py
│
├── certificates/
├── storage/
│   ├── transfers/
│   └── client_transfers/
│
├── pyproject.toml
├── poetry.lock
├── .pre-commit-config.yaml
└── README.md
```

### Description des composants

**Client :** gère la connexion au serveur, les informations système, les informations réseau et les transferts autorisés.

**Serveur :** gère les connexions, les authentifications, les sessions, les décisions de transfert et l'interface opérateur.

**Shared :** contient les éléments partagés entre le client et le serveur, notamment le protocole de communication et les outils communs.

**Tests :** regroupe les tests automatisés permettant de vérifier le fonctionnement des différents composants.

## 5. Prérequis

Avant d'installer le projet, il faut disposer de :

- Python 3.14 ou version compatible avec le projet.
- Poetry 2.x.
- Git.
- Un terminal PowerShell ou équivalent.

## 6. Installation

Cloner le dépôt :

```bash
git clone <URL_DU_DEPOT>
cd Rat
```

Installer les dépendances :

```bash
poetry install
```

Activer l'environnement virtuel :

```bash
poetry shell
```

Si la commande `poetry shell` n'est pas disponible, utiliser directement :

```bash
poetry run python --version
```

## 7. Configuration

### Variables d'environnement

Le serveur et le client utilisent notamment les variables suivantes :

| Variable | Description |
|---|---|
| PRAS_HOST | Adresse d'écoute du serveur |
| PRAS_PORT | Port du serveur |
| PRAS_SERVER_HOST | Adresse du serveur côté client |
| PRAS_SERVER_PORT | Port du serveur côté client |
| PRAS_AGENT_ID | Identifiant du client |
| PRAS_SHARED_TOKEN | Secret partagé d'authentification |
| PRAS_WEB_TOKEN | Jeton de l'interface web (vide = web désactivé) |
| PRAS_WEB_HOST / PRAS_WEB_PORT | Écoute de l'interface web (défaut 127.0.0.1:8080) |
| PRAS_DIAGNOSTIC_DESTINATIONS | Destinations de diagnostic supplémentaires, côté client, séparées par des virgules |
| PRAS_SEARCH_DIRECTORIES | Dossiers de recherche supplémentaires, côté client, séparés par `;` sous Windows |

Le secret partagé doit être configuré de manière sécurisée et ne doit jamais être publié dans le dépôt.

### Certificats TLS

Le dossier `certificates/` contient les certificats nécessaires à la communication TLS.

Le certificat serveur et sa clé privée doivent être générés et configurés avant le démarrage.

La clé privée ne doit jamais être partagée ou versionnée.

## 8. Démarrage de l'application

### Lancer le serveur

```bash
poetry run python -m server.main
```

### Lancer un client

Dans un autre terminal :

```bash
poetry run python -m client.main
```

Avant de lancer le client, vérifier que les paramètres de connexion, l'identifiant de l'agent et le secret partagé sont correctement configurés.

### Activer l'interface web (facultatif)

```bash
# même terminal que le serveur, avant de le lancer
export PRAS_WEB_TOKEN="un-secret-long"   # $env:PRAS_WEB_TOKEN sous PowerShell
poetry run python -m server.main
```

Puis ouvrir `http://127.0.0.1:8080`. Voir `docs/web.md`.

### Déploiement avec Docker

```bash
cp .env.example .env   # puis renseignez les secrets
docker compose up --build -d
```

Le serveur et l'interface web démarrent en conteneur. Voir `docs/docker.md`.

### Démonstration

Une vidéo du fonctionnement est fournie : [`docs/demo/pras-demo.mp4`](docs/demo/pras-demo.mp4).

## 9. Fonctionnement des transferts de fichiers

Les transferts suivent un processus contrôlé :

1. L'utilisateur du client sélectionne explicitement un fichier autorisé.
2. Le client transmet une demande de transfert.
3. L'opérateur examine et approuve ou refuse la demande.
4. Le client confirme le transfert.
5. Le fichier est transféré par blocs.
6. L'intégrité est vérifiée à l'aide d'une empreinte SHA-256.
7. Le résultat est communiqué aux deux parties.

Les transferts sont limités aux répertoires prévus par l'application.

## 10. Journalisation

PRAS utilise le module `logging` de Python.

Les journaux sont séparés entre le client et le serveur :

- `server/logs/server.log`
- `client/logs/client.log`

La rotation automatique des journaux est configurée avec :

- Taille maximale : 5 Mo.
- Nombre de sauvegardes : 5.
- Encodage : UTF-8.

Les journaux permettent de suivre les événements importants, les connexions et les erreurs.

### Journalisation plutôt qu'affichage brut

PRAS sépare deux canaux :

- **Évènements, connexions et erreurs** passent par le module `logging`
  (fichier rotatif + console). C'est le cas de toute la logique métier (serveur,
  autorisations, opérations).
- **La console interactive** (menus, invites, tableaux) écrit sur la sortie
  standard via une unique fonction `display()`, point de sortie centralisé qui
  recopie aussi chaque ligne dans les journaux au niveau debug.

Le code applicatif n'utilise donc pas `print` directement : il appelle `display`
pour l'interface ou le `logger` pour les évènements.

## 11. Tests et qualité du code

Lancer l'ensemble des tests :

```bash
poetry run pytest -q
```

Mesurer la couverture :

```bash
poetry run pytest --cov=client --cov=server --cov=shared --cov-report=term-missing
```

Vérifier la qualité du code :

```bash
poetry run ruff check .
```

Vérifier le formatage :

```bash
poetry run ruff format --check .
```

Exécuter les contrôles pre-commit :

```bash
poetry run pre-commit run --all-files
```

## 12. Sécurité

Le projet repose sur plusieurs mécanismes de sécurité :

- Communication chiffrée avec TLS.
- Authentification des agents.
- Validation des messages reçus.
- Refus des noms de fichiers trompeurs et neutralisation des caractères de contrôle envoyés par les agents.
- Gestion des sessions.
- Permissions temporaires liées à une session (voir `docs/permissions.md`).
- Autorisation explicite des transferts.
- Vérification de l'intégrité des fichiers.
- Limitation de la taille des transferts.
- Journalisation des opérations.

L'application est destinée à un environnement de test et d'administration autorisé.

## 13. Évolutions envisagées

Les évolutions pourront notamment porter sur :

- L'amélioration de la couverture des tests.
- Le renforcement de la gestion des erreurs.
- L'amélioration de l'interface opérateur.
- L'amélioration de la documentation technique.
- L'ajout de scénarios de tests d'intégration et de bout en bout.

## 14. Auteur

**Projet académique : PRAS**

Plateforme de Supervision et d'Administration.

Technologies principales : Python, asyncio, TLS, pytest et Poetry.
