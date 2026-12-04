# P0 — Isolation tenant du webhook WhatsApp

Référence de départ : `b93093936598419570cf1cc2b9c884c72a5b0535`.

## Défaut confirmé

Le handler accusait un payload contenant un `phone_number_id` inconnu, puis appelait tout de même `process_webhook_event()` depuis une session plateforme. Les mises à jour cherchaient `NotificationEvent` et `MessageItem` uniquement par `provider_message_id`. En connaissant un identifiant fournisseur valide, un payload non signé pouvait donc modifier le statut d'un autre établissement.

Un second défaut de défense en profondeur permettait à un webhook correctement signé pour le tenant A de présenter l'identifiant fournisseur du tenant B. Le filtrage applicatif ne liait pas l'identifiant au tenant résolu.

## Correction

- Un numéro Meta inconnu reçoit toujours HTTP 200 pour éviter les répétitions fournisseur, mais retourne `processed=false` sans traiter le payload.
- Le tenant résolu est transmis au service.
- Les recherches de `NotificationEvent` et `MessageItem` filtrent aussi `tenant_id`.
- La déduplication et la persistance des messages entrants sont limitées au tenant résolu.
- Aucun changement de schéma, migration, politique RLS, secret ou mécanisme d'authentification.

## Tests du 4 décembre 2026

| Environnement | Résultat |
|---|---|
| SQLite, trois modules WhatsApp | 58 réussis |
| PostgreSQL 16.2 jetable, migrations jusqu'à `20261130_0002` | 58 réussis |

Les nouveaux tests prouvent qu'un numéro inconnu ne modifie ni événement de notification ni message de conversation, et qu'une signature valide du tenant A ne permet pas de modifier l'événement du tenant B.

Tous les appels Meta sont simulés ou absents. Aucune donnée ni infrastructure de production n'est utilisée.

## Risques résiduels

- La sécurité dépend de l'unicité opérationnelle de `whatsappPhoneId` dans la configuration des tenants. Une contrainte de schéma n'est pas ajoutée dans ce correctif.
- En développement, un tenant connu sans secret continue d'accepter un webhook non signé comme prévu par le comportement existant. Production et staging restent stricts.
- Les payloads sans `phone_number_id` sont maintenant accusés mais ignorés. Cette décision est fail-closed et doit rester compatible avec les formats documentés par Meta.

## Rollback

Le rollback est applicatif et ne nécessite aucune restauration de schéma. Revenir au commit précédent réintroduit toutefois la mutation inter-tenant. Si un retour arrière est indispensable, désactiver d'abord le webhook public ou filtrer la route à l'entrée jusqu'au rétablissement du correctif.
