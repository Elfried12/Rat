# Interface web de l'opérateur

Une console web, servie par aiohttp, double la console texte : elle montre l'état
du serveur et déclenche les mêmes actions. Toute opération passe par le même
circuit de consentement : **le poste distant doit accepter chaque demande**. Le
web ne contourne rien.

## Activation

L'interface ne démarre que si un jeton est défini. Avant de lancer le serveur :

```powershell
$env:PRAS_WEB_TOKEN = "un-secret-long-et-aléatoire"
poetry run python -m server.main
```

Puis ouvrir `http://127.0.0.1:8080` et saisir ce jeton.

| Variable | Rôle | Défaut |
|---|---|---|
| `PRAS_WEB_TOKEN` | Jeton d'accès ; sans lui, le web reste éteint | (aucun) |
| `PRAS_WEB_HOST` | Adresse d'écoute | `127.0.0.1` |
| `PRAS_WEB_PORT` | Port | `8080` |
| `PRAS_WEB_TLS` | `1` pour servir en HTTPS avec le certificat du serveur | désactivé |

## Sécurité

- **Écoute locale par défaut.** Pour un accès distant, mettre `PRAS_WEB_TLS=1` et
  ouvrir le port sciemment ; le jeton voyage alors chiffré.
- **Jeton par en-tête `Authorization`**, comparé en temps constant. Aucun cookie
  n'est utilisé, ce qui met l'API à l'abri des requêtes forgées par un autre site.
- **En-têtes stricts** sur chaque réponse : `Content-Security-Policy` qui interdit
  toute ressource externe, `X-Content-Type-Options`, `Referrer-Policy`.
- **Lecture de fichiers bornée** au dossier de l'agent : le nom demandé est validé
  et le chemin vérifié, ce qui bloque les traversées de répertoires.
- Le jeton du web est distinct de `PRAS_SHARED_TOKEN` (authentification des agents).

## Ce que l'opérateur peut faire

- Voir les agents connectés, les demandes de transfert, les permissions actives
  et un flux d'évènements en direct (actualisé toutes les 2 s).
- Approuver ou refuser une demande de transfert ; révoquer une permission.
- Déclencher `network`, `audit`, `screenshot`, `photo`, un diagnostic, une
  recherche ou l'envoi d'un fichier de `storage/outgoing`.
- Consulter les informations réseau, les captures et photos, et les rapports
  d'audit enregistrés.

## Points d'entrée

| Méthode | Chemin | Rôle |
|---|---|---|
| GET | `/api/state` | État complet et évènements depuis `?since=` |
| POST | `/api/requests/{id}/decision` | Approuver ou refuser (`{"approved": bool}`) |
| POST | `/api/permissions/{id}/revoke` | Révoquer une permission |
| POST | `/api/agents/{id}/operations` | Lancer une opération (`{"op": …}`) |
| GET | `/api/agents/{id}/network` | Dernières informations réseau |
| GET | `/api/agents/{id}/images` · `/images/{nom}` | Captures et photos |
| GET | `/api/agents/{id}/audits` · `/audits/{nom}` | Rapports d'audit |

Sans console (par exemple en conteneur), le serveur se passe de la saisie
interactive et tourne jusqu'à un signal d'arrêt ; l'interface web reste le seul
moyen de le piloter.
