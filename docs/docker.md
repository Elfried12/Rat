# Déploiement avec Docker

Conteneurise le **serveur** PRAS et son interface web. Le client s'exécute
normalement sur les postes à administrer ; un service client de démonstration
est fourni pour tester.

## Prérequis

Docker et le plugin Docker Compose v2 (`docker compose`).

## Démarrage

```bash
cp .env.example .env
# éditez .env : mettez des secrets longs pour PRAS_SHARED_TOKEN et PRAS_WEB_TOKEN
docker compose up --build -d
```

Puis ouvrez `http://127.0.0.1:8765` et saisissez `PRAS_WEB_TOKEN`.

Au premier démarrage, le conteneur génère son certificat TLS dans le volume
`certificates`. Le serveur d'agents écoute sur `8888`, l'interface web sur `8765`.

## Ce qui est conservé

Trois volumes nommés survivent aux redémarrages :

| Volume | Contenu |
|---|---|
| `certificates` | Certificat et clé TLS générés au premier lancement |
| `storage` | Transferts, captures, photos et rapports d'audit reçus |
| `logs` | Journaux du serveur |

`docker compose down` arrête les conteneurs ; ajoutez `-v` pour effacer aussi
ces volumes.

## Connecter un agent

### Depuis l'hôte

L'agent vérifie le certificat du serveur ; récupérez-le d'abord :

```bash
docker compose cp server:/app/certificates/server.crt ./certificates/server.crt
$env:PRAS_SHARED_TOKEN = "le-secret-partagé"
$env:PRAS_SERVER_PORT = "8888"
poetry run python -m client.main
```

### Client de démonstration (Linux, dans un conteneur)

```bash
docker compose --profile demo run --rm client
```

Il partage le certificat par le volume et se connecte au service `server`. La
session est interactive : répondez `accept <numéro>` aux demandes. Sous Linux et
sans écran, il couvre les transferts, la recherche et le diagnostic disque, mais
**pas** la capture d'écran, la webcam ni les contrôles d'audit propres à Windows.

## Sécurité

- Les ports ne sont publiés que sur `127.0.0.1`. Pour un accès distant, activez
  TLS (`PRAS_WEB_TLS=1`) et ouvrez le port sciemment ; le jeton voyage alors
  chiffré.
- Le conteneur tourne sous un utilisateur non privilégié (`pras`, UID 10001).
- Les secrets viennent de `.env`, qui n'est ni versionné ni copié dans l'image.
  Sans eux, `docker compose up` s'arrête avec un message explicite.
- Le serveur s'arrête proprement sur `SIGTERM` (`docker compose stop`).
