# Diagnostics prédéfinis

Le catalogue est défini dans `shared/diagnostics.py`. PRAS n'exécute aucune
commande libre : un diagnostic absent du catalogue est refusé par le serveur,
puis par le client.

| Commande | Permission | Durée max. | Méthode |
|---|---|---|---|
| `run ping <destination>` | `diagnostics.ping` | 15 s | Programme `ping` du système, sans shell |
| `run dns <destination>` | `diagnostics.command` | 10 s | Résolveur du système |
| `run port <destination> <port>` | `diagnostics.command` | 5 s | Connexion TCP, sans envoi de données |
| `run disk` | `diagnostics.command` | 10 s | `psutil` |

La sortie est limitée à 4096 caractères et nettoyée avant affichage.

## Destinations autorisées

`ping`, `dns` et `port` ne visent que les destinations listées sur le client :
`127.0.0.1` et l'adresse du serveur PRAS. Pour en ajouter, avant de lancer le
client :

```powershell
$env:PRAS_DIAGNOSTIC_DESTINATIONS = "192.168.1.1,example.com"
```

- La comparaison est exacte : pas de plage d'adresses ni de sous-domaine.
- Le serveur ne peut ni lire ni modifier cette liste.
- Une destination hors liste est refusée sans déranger l'utilisateur.
- Une valeur mal formée empêche le client de démarrer.

## Consentement

L'accord vaut 300 s pour **un** diagnostic, vers toutes les destinations
autorisées. L'utilisateur voit cette portée avant d'accepter, et chaque
exécution est annoncée. Accepter `port` n'autorise pas `disk`.
`revoke diagnostics.command` retire l'accord pour `dns`, `port` et `disk`.

## Ajouter un diagnostic

1. Le déclarer dans `DIAGNOSTICS` (`shared/diagnostics.py`).
2. L'exécuter dans `DiagnosticRunner._execute` (`client/modules/diagnostics.py`).
3. Tester ses paramètres invalides, son échec et son délai dépassé.
