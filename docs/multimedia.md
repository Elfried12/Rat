# Fonctions multimédias

Seule la capture d'écran existe. La caméra, la vidéo et le micro ne sont pas
développés : leurs permissions sont déclarées, mais le client les refuse.

## Capture d'écran

1. L'opérateur tape `screenshot [motif]`.
2. L'utilisateur accepte ou refuse avec `accept` ou `refuse`.
3. S'il accepte, l'écran principal est capturé après 3 s.
4. L'image s'ouvre sur son poste. **Rien n'est encore envoyé.**
5. Il tape `share` pour l'envoyer ou `discard` pour la supprimer. Sans réponse
   sous 120 s, elle est supprimée.

### Règles

- L'image aperçue est exactement celle qui est envoyée.
- Un accord vaut pour une seule capture (permission à usage unique).
- Une seule image par demande, jamais de capture périodique.
- Seul l'écran principal est capturé.
- L'aperçu est supprimé après la décision, à la déconnexion ou, à défaut, au
  démarrage suivant du client.
- L'image est en JPEG de 700 Ko au plus. Un très grand écran peut être réduit.
- Le serveur vérifie la taille et le format apparent, sans décoder l'image.
- Il conserve les 10 dernières captures de chaque agent dans
  `storage/captures/<agent>`, hors de Git.
