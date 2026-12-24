# Audit de sécurité

`audit` contrôle six réglages d'un poste Windows, après accord de l'utilisateur.
L'audit est en lecture seule : il ne modifie rien et ne demande aucun droit
supplémentaire.

| Contrôle | Source | Signalé comme risque si |
|---|---|---|
| Pare-feu | `Get-NetFirewallProfile` (politique appliquée) | Un profil est désactivé |
| Antivirus | `Get-MpComputerStatus`, Centre de sécurité | Aucun antivirus actif, protection en temps réel coupée ou signatures de plus de 7 jours |
| Mises à jour | Agent Windows Update, sans accès à Internet | Des mises à jour sont en attente |
| UAC | Registre (`EnableLUA`) | Désactivé |
| Bureau à distance | Registre (`fDenyTSConnections`) | Activé |
| Chiffrement du disque système | Propriété BitLocker de l'Explorateur | Absent ou suspendu |

## Statuts

- `[ OK ]` : le réglage a été lu et il est satisfaisant.
- `[RISQUE]` : le réglage a été lu et il expose le poste.
- `[  ?  ]` : non vérifiable. Une erreur ou une réponse inattendue donne toujours
  ce statut, jamais « OK ».

## Limites

- Un autre antivirus que Defender est nommé, mais son état n'est pas évalué.
- « Aucune mise à jour » reflète la dernière recherche de Windows. Au-delà de
  30 jours, le résultat devient non vérifiable.
- L'état BitLocker vient d'une propriété que Microsoft ne documente pas : seules
  les valeurs 1, 2 et 5 sont interprétées.
- Ces six contrôles ne remplacent pas un audit complet.

## Données

Le rapport ne contient ni compte, ni mot de passe, ni condensat, ni clé.
Il est enregistré en JSON dans `storage/audits/<agent>`, hors de Git. Seuls les
10 derniers rapports de chaque agent sont conservés. Ce dossier décrit les
faiblesses des postes : son accès doit rester limité à l'opérateur.

## Consentement

L'accord (`security.audit`) est à usage unique : chaque audit exige une nouvelle
réponse. L'utilisateur est prévenu que le rapport sera conservé sur le serveur.
