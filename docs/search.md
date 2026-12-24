# Recherche de fichiers

L'opérateur cherche des fichiers par leurs caractéristiques, après accord de
l'utilisateur. Le poste ne transmet que des noms, tailles et dates : aucun
fichier n'est ouvert ni envoyé.

## Utilisation

```text
search nom=rapport ext=pdf
search min=1mo apres=2026-01-01 avant=2026-07-01
search nom="compte rendu"
```

| Critère | Signification |
|---|---|
| `nom=` | Texte contenu dans le nom, sans tenir compte des majuscules |
| `ext=` | Extension exacte, avec ou sans point |
| `min=`, `max=` | Taille, en octets ou avec `ko`, `mo`, `go` (bornes incluses) |
| `apres=` | Modifié à partir de cette date, incluse |
| `avant=` | Modifié avant cette date, exclue |

Au moins un critère est obligatoire, et tous doivent être satisfaits. Un nom
contenant une espace ou une apostrophe se met entre guillemets.

## Dossiers autorisés

La liste est fixée sur le client. Par défaut : `storage/client_transfers` et
`storage/client_received`. Pour en ajouter, avant de lancer le client :

```powershell
$env:PRAS_SEARCH_DIRECTORIES = "C:\Labo\Documents;D:\Partage"
```

Un dossier introuvable ou sensible, ou un disque entier, empêche le client de
démarrer.

## Protections

- Jamais parcourus : `Windows`, `Program Files`, `ProgramData`, `AppData`,
  `certificates`, la corbeille et les dossiers commençant par un point.
- Jamais listés : les fichiers commençant par un point et ceux dont l'extension
  désigne une clé ou un coffre de mots de passe (`.key`, `.pem`, `.kdbx`, etc.).
- Les liens symboliques et les jonctions ne sont pas suivis.
- Les chemins affichés sont relatifs au dossier autorisé.
- Limites : 50 résultats, 50 000 éléments, 10 niveaux et 20 s. L'opérateur est
  prévenu quand la recherche est incomplète.

Ces listes réduisent le risque, mais ne reconnaissent pas un fichier confidentiel
au nom ordinaire. La vraie protection est le choix des dossiers autorisés.

## Consentement

L'accord (`files.search`) vaut 300 s pour toute recherche dans les dossiers
autorisés. L'utilisateur voit cette portée avant d'accepter, et chaque recherche
est annoncée. Récupérer un fichier trouvé reste sa décision, avec `send`, depuis
`storage/client_transfers`.
