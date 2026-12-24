# Permissions PRAS

## État actuel

Le gestionnaire (`server/services/permission_manager.py`) est prêt et testé, mais
aucune opération ne l'appelle encore. Les transferts restent contrôlés par
`TransferAuthorization`. La première opération branchée sera la consultation
réseau à la demande, avec le consentement local.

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
| Usage unique | `transfer.client_to_server`, `transfer.server_to_client`, `screen.capture`, `camera.snapshot`, `camera.stream`, `audio.record` | `operation_id` obligatoire, octroi supprimé à la première utilisation |
| Réutilisable | `system.read`, `network.read`, `diagnostics.ping`, `diagnostics.command`, `files.search`, `security.audit`, `input.simulation` | Valable jusqu'à l'expiration ou la révocation |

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
