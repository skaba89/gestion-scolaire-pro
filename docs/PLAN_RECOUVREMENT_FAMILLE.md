# Plan soumis à approbation — relances d'impayés et compte famille

**Statut : PROPOSÉ le 14 décembre 2026. Aucun code écrit.** Finance, migration et nouveaux points d'entrée :
accord explicite du mainteneur requis (`CLAUDE.md`).

## Constats (lecture de `main`, `1e9838e6`)

| # | Constat | Où | Effet |
|---|---|---|---|
| 1 | Aucun code du serveur ne pose le statut `OVERDUE` ; le bouton de relance groupée l'exige | `FinanceDashboard.tsx`, `payments.py` | bouton toujours grisé, « en retard » toujours à 0 |
| 2 | La relance ne lit que `PENDING` et `OVERDUE` | `send_payment_reminders` | une facture payée en partie n'est jamais relancée |
| 3 | `LIMIT 100` sans ordre, appliqué aux couples facture-parent | idem | au-delà, des familles sont oubliées sans avertissement |
| 4 | Un message par facture | idem | trois enfants : trois messages |
| 5 | L'échéancier n'est pas lu | idem | une tranche en retard ne déclenche rien avant l'échéance finale |
| 6 | La préférence « paiements » du parent n'est pas lue à l'envoi | `notification_preferences` | un refus n'est pas respecté |
| 7 | Aucune relance planifiée | `workers/tasks.py` | tout dépend d'un clic |

Déjà en place et réutilisé : envoi WhatsApp tracé, push, SMS et e-mail ; tâches planifiées ; échéanciers ; lien
parent-élève ; encaissement atomique et idempotent.

## Règle commune

Une somme est **en retard** si sa date est passée et qu'il reste un solde. Ce retard est **calculé à la lecture**,
jamais stocké. Avec un échéancier, le montant en retard est : total des tranches échues moins total déjà payé, au
minimum zéro.

## Lot 1 — Corriger la relance existante (sans migration)

- Relancer toute facture échue avec un solde, y compris `PARTIAL` ; exclure brouillons, annulées et soldées.
- Un message par parent et par envoi, avec le détail par enfant.
- Traiter toutes les familles par paquets, dans un ordre fixe ; annoncer le nombre réel.
- Respecter la préférence « paiements » ; la notification dans l'application reste.
- Activer le bouton selon le retard calculé, avec un aperçu « N familles, montant total » avant l'envoi.
- Fichiers : `payments.py`, nouveau `services/collections.py`, `FinanceDashboard.tsx`, `RevenueCharts.tsx`, locales, tests.
- Le modèle WhatsApp actuel ne décrit qu'une facture. Un modèle « famille » doit être validé par Meta ; d'ici là,
  plusieurs factures : total et référence de la plus ancienne.

## Lot 2 — Compte famille

- `GET /payments/families/{parent_id}/` (`payments:read`) et `GET /parents/family-account/` (parent connecté) :
  enfants, factures, total dû, total en retard.
- `POST /payments/families/{parent_id}/register/` (`payments:write`) : un encaissement au guichet réparti sur
  plusieurs factures, de la plus ancienne à la plus récente, répartition visible et modifiable avant validation.
- Tout ou rien, dans une transaction ; factures verrouillées par identifiant croissant ; clé d'idempotence
  obligatoire ; un paiement par facture et un numéro de reçu commun, dans `notes` au départ (sans migration).
- Hors lot : paiement Mobile Money groupé. L'initiation actuelle verrouille une facture à la fois ; ce point
  attend la recette réelle des opérateurs.

## Lot 3 — Relances automatiques (une migration)

- **Désactivées par défaut.** Chaque école les active dans ses paramètres, après un aperçu.
- Étapes proposées : 3 jours avant, 3 jours après, 15 jours après ; modifiables.
- Tâche quotidienne à 9 h (Conakry), jamais le dimanche ; un message au plus par famille et par jour.
- WhatsApp d'abord ; SMS seulement si WhatsApp échoue, avec un plafond mensuel par école.
- Table `payment_reminder_log` : unicité (établissement, parent, étape, échéance), politique RLS. Une tâche
  relancée ne renvoie rien.
- Arrêt immédiat si la famille a soldé ; solde relu juste avant l'envoi.
- Migration à la suite de la dernière révision fusionnée ; à coordonner avec #759.

## Risques et maîtrise

| Risque | Maîtrise |
|---|---|
| Message à une mauvaise famille | lien parent-élève filtré par établissement, tests croisés, aperçu |
| Relance d'une famille à jour | solde relu avant l'envoi |
| Premier envoi massif : d'anciens impayés deviennent visibles | aperçu obligatoire ; Lot 3 ignore les retards antérieurs à son activation, sauf choix contraire |
| Double encaissement | idempotence obligatoire, verrou, test à 20 requêtes simultanées |
| Parents séparés | chaque parent lié voit les enfants qui lui sont liés ; rien sur l'autre parent |
| Coût SMS | plafond mensuel, compteur visible |
| Données personnelles | numéros masqués dans les journaux, aucun envoi réel pendant les tests |

## Tests exigés

Cas nominal, 401, 403, autre établissement, autre famille, périmètre par cycle, facture partielle, échéancier,
plus de 100 familles, préférence refusée, double envoi, encaissement concurrent, somme des paiements égale au
montant reçu. PostgreSQL réel avec RLS. Essai sur la REC, opérateurs et messages simulés.

## Retour arrière

Lots 1 et 2 : annuler la PR, aucune donnée à reprendre. Lot 3 : désactiver le réglage, puis `downgrade`.

## Décisions attendues

- [ ] Plan approuvé, une PR brouillon par lot, dans l'ordre 1, 2, 3
- [ ] Étapes de relance (proposées : J-3, J+3, J+15)
- [ ] Plafond d'un montant de facture : 10 000 000 GNF aujourd'hui (`InvoiceCreateBody`). Suffisant pour vos écoles ?

Approbateur et date : _à renseigner par le mainteneur_
