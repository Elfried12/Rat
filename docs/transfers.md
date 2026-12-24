# Transferts de fichiers

| Sens | Déclenché par | Dossier source | Dossier de réception |
|---|---|---|---|
| Client vers serveur | `send <fichier>` (client) | `storage/client_transfers` | `storage/transfers/<agent>` |
| Serveur vers client | `push <fichier>` (serveur) | `storage/outgoing` | `storage/client_received` |

Taille maximale : 10 Mo (`MAX_TRANSFER_SIZE` dans les deux `settings.py`).

## Serveur vers client

1. L'opérateur dépose un fichier dans `storage/outgoing`, puis tape
   `push <fichier>`. Taper la commande vaut approbation.
2. L'utilisateur voit le nom, la taille, l'empreinte et le dossier de réception.
3. Il répond `accept <numéro>` ou `refuse <numéro>`. Le silence vaut refus.
4. Le fichier est envoyé par blocs de 64 Ko, chacun acquitté par le client.
5. Le client vérifie la taille et l'empreinte SHA-256, puis donne au fichier son
   nom définitif.

### Règles

- L'accord vaut pour ce seul fichier (permission à usage unique).
- PRAS n'ouvre et n'exécute jamais un fichier reçu.
- Tous les types de fichiers sont acceptés. Ceux qui peuvent exécuter du code
  déclenchent un avertissement (`EXECUTABLE_EXTENSIONS`).
- Un fichier existant n'est jamais écrasé : `a.txt` devient `a (1).txt`.
- Le contenu est figé au moment de la commande : modifier le fichier ensuite ne
  change pas ce qui est envoyé.
- Un fichier incomplet ou altéré est supprimé. Il n'y a pas de reprise.

### Interruption

| Cause | Effet |
|---|---|
| `cancel` sur le serveur | Demande retirée ou transfert arrêté des deux côtés |
| `cancel` sur le client | Transfert arrêté des deux côtés |
| Déconnexion | Fichier partiel supprimé |
| Client muet pendant 30 s | Le serveur abandonne |
| Transfert de plus de 300 s | Le client abandonne |
| Arrêt brutal du client | Fichier partiel supprimé au démarrage suivant |

### Messages

| Émetteur | Message | Contenu |
|---|---|---|
| Serveur | `FILE_PUSH_DATA` | `request_id`, `transfer_id`, `data` (Base64) |
| Serveur | `FILE_PUSH_COMPLETE` | `request_id`, `transfer_id` |
| Client | `FILE_PUSH_ACK` | `request_id`, `ok`, `error` |
| Serveur | `FILE_PUSH_CANCEL` | `transfer_id` |

La demande d'accord utilise `CONSENT_REQUEST` (voir `docs/permissions.md`).
