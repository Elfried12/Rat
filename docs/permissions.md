# Permissions PRAS

## État actuel

| Opération | Contrôle |
|---|---|
| Consultation réseau (`network`) | Consentement local, puis `network.read` |
| Diagnostics (`run`) | Consentement local, puis `diagnostics.ping` ou `diagnostics.command` |
| Transfert serveur vers client (`push`) | Consentement local, puis `transfer.server_to_client` |
| Recherche de fichiers (`search`) | Consentement local, puis `files.search` |
| Audit de sécurité (`audit`) | Consentement local à usage unique, puis `security.audit` |
| Capture d'écran (`screenshot`) | Consentement local, puis `screen.capture`, aperçu et confirmation avant envoi |
| Photo par webcam (`photo`) | Consentement local, puis `camera.snapshot`, aperçu et confirmation avant envoi |
| Transfert client vers serveur | `TransferAuthorization` (hors gestionnaire) |
| Informations système | Envoyées à la connexion, sans demande |
| Autres permissions | Déclarées, aucune opération ne les utilise encore |

## Règles

- Une permission absente de `ALLOWED_PERMISSIONS` est refusée.
- Un octroi exige l'approbation de l'opérateur **et** l'accord local du client.
- Un octroi est lié à un agent, à une session et à une durée (24 h au maximum).
- La durée est mesurée par une horloge monotone : changer l'heure du système
  n'a aucun effet.
- La déconnexion d'un agent révoque les octrois de sa session.
- Un nouvel octroi remplace le précédent s'il vise la même opération.

## Usage unique ou réutilisable

| Type | Permissions | Comportement |
|---|---|---|
| Usage unique | `transfer.client_to_server`, `transfer.server_to_client`, `security.audit`, `screen.capture`, `camera.snapshot`, `camera.stream`, `audio.record` | `operation_id` obligatoire, octroi supprimé à la première utilisation |
| Réutilisable | `system.read`, `network.read`, `diagnostics.ping`, `diagnostics.command`, `files.search`, `input.simulation` | Valable jusqu'à l'expiration ou la révocation |

## Utilisation dans le code

- `authorize()` : à appeler juste avant d'exécuter une opération. Journalise la
  décision et consomme les octrois à usage unique.
- `check()` : consulte l'état, sans rien consommer.

## Commandes de l'opérateur

| Commande | Fonction |
|---|---|
| `permissions` | Afficher les permissions actives et leur durée restante |
| `revoke <permission_id>` | Révoquer immédiatement une permission |

## Journalisation

Sont journalisés : octroi, refus et motif, utilisation, consommation,
remplacement, révocation et expiration. L'expiration est constatée au prochain
appel du gestionnaire : son horodatage peut donc être postérieur à l'échéance.

## Consentement local

| Étape | Émetteur | Message | Contenu |
|---|---|---|---|
| 1 | Serveur | `CONSENT_REQUEST` | `request_id`, `permission`, `reason`, `operation_id`, `parameters` |
| 2 | Client | `CONSENT_RESPONSE` | `request_id`, `approved`, `error` |
| 3 | Serveur | `NETWORK_INFO_REQUEST` | `request_id` |
| 4 | Client | `NETWORK_INFO_RESULT` | `request_id`, `network_info` ou `error` |

Un diagnostic utilise `DIAGNOSTIC_REQUEST` et `DIAGNOSTIC_RESULT` aux étapes 3
et 4 (voir `docs/diagnostics.md`).

`CONSENT_REVOKED` (client, `permission`) signale un accord retiré.

- L'utilisateur dispose de 60 s pour répondre. Le silence vaut refus.
- Un accord autorise les lectures pendant 300 s. Chaque lecture est annoncée
  sur la console du client.
- Le client vérifie son propre accord avant et après la collecte : un serveur
  qui sauterait le consentement n'obtient rien.
- Le texte décrivant l'action est défini par le client. Seul le motif vient de
  l'opérateur, et il est nettoyé avant affichage.
- Une réponse n'est acceptée qu'une fois, dans la session de la demande.
- La déconnexion efface demandes et accords des deux côtés.

### Commandes de l'utilisateur local

| Commande | Fonction |
|---|---|
| `accept <numéro>` | Accepter une demande |
| `refuse <numéro>` | Refuser une demande |
| `consents` | Afficher les demandes et les accords en cours |
| `revoke <permission>` | Retirer un accord, par exemple `revoke network.read` |
