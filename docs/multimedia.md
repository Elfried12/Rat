# Fonctions multimédias

| Commande | Image | Permission |
|---|---|---|
| `screenshot [motif]` | Écran principal | `screen.capture` |
| `photo [motif]` | Première webcam du poste | `camera.snapshot` |

La vidéo et le micro ne sont pas développés : leurs permissions sont déclarées,
mais le client les refuse.

## Déroulement

1. L'opérateur tape la commande.
2. L'utilisateur accepte ou refuse avec `accept` ou `refuse`.
3. S'il accepte, l'image est prise après 3 s, annoncées sur sa console.
4. L'image s'ouvre sur son poste. **Rien n'est encore envoyé.**
5. Il tape `share` pour l'envoyer ou `discard` pour la supprimer. Sans réponse
   sous 120 s, elle est supprimée.

## Règles

- L'image aperçue est exactement celle qui est envoyée.
- Un accord vaut pour une seule image et une seule source : accepter une capture
  d'écran n'autorise pas la caméra.
- L'aperçu est supprimé après la décision, à la déconnexion ou, à défaut, au
  démarrage suivant du client.
- L'image est en JPEG de 700 Ko au plus. Une grande image peut être réduite.
- Le serveur vérifie la taille et le format apparent, sans décoder l'image.
- Il conserve les 10 dernières captures et les 10 dernières photos de chaque
  agent dans `storage/captures/<agent>`, hors de Git.

## Caméra

- Elle n'est ouverte que le temps de la photo, soit une à deux secondes. Aucun
  son n'est enregistré.
- Son voyant est commandé par le matériel. PRAS ne le modifie pas et ne peut pas
  garantir sa présence : l'annonce sur la console est l'indicateur de PRAS.
- Si elle est absente, déjà utilisée ou bloquée par les paramètres de
  confidentialité de Windows, l'opérateur reçoit « aucune caméra utilisable ».
