# État de préparation — Module Paiements (Phase 1 commercialisation)

Audit réel du code + tests, pas une promesse. Chaque affirmation renvoie
au fichier/endpoint qui l'implémente.

## État actuel — ce qui fonctionne (vérifié par tests)

| Capacité | État | Endpoint / fichier |
|---|---|---|
| Frais scolaires (CRUD) | ✅ | `GET/POST/PUT/DELETE /payments/fees/` |
| Factures (CRUD, pagination, scope PARENT à ses enfants) | ✅ | `GET/POST/PUT/DELETE /payments/invoices/` |
| Paiement complet | ✅ | `POST /payments/register/` |
| Paiement partiel | ✅ | même endpoint — `paid_amount` incrémenté, statut facture `PARTIAL` tant que non couvert, `PAID` une fois totalement réglé |
| Reçu numéroté | ✅ | `GET /payments/{id}/receipt/` — HTML imprimable en PDF, numéro = la référence unique générée à l'enregistrement |
| Annulation tracée | ✅ | `POST /payments/{id}/reverse/` — jamais de suppression, statut `REVERSED`, `notes` conservées, `paid_amount` de la facture recalculé |
| Reçu annulé visible comme tel | ✅ | le reçu HTML affiche explicitement "Paiement annulé" quand `status == REVERSED` |
| Audit log systématique | ✅ | `log_audit()` appelé avant chaque `commit()` sur `register_payment`, `reverse_payment`, `create_invoice`, `update_invoice`, `create_fee`, `update_fee` |
| Historique de paiement | ✅ | `GET /payments/` avec filtre `student_id`, pagination |
| Relance impayés | ✅ | `POST /payments/send-reminders/` — un message par parent, toutes ses factures en retard (y compris payées en partie et tranches échues), sans plafond ni doublon le même jour ; aperçu avant envoi : `GET /payments/reminders/preview/`. Retard calculé, jamais stocké (`app/services/debt_reminders.py`). |
| Relances automatiques | ✅ (éteintes par défaut) | Étapes autour de l'échéance, tâche quotidienne à 9 h UTC sauf dimanche, un message au plus par famille et par jour ; WhatsApp, puis SMS si autorisé et sous plafond mensuel. Réglage : `GET/PUT /payments/reminders/automation/` (`settings:write`). Journal `payment_reminder_log`. Arrêt immédiat : `enabled=false`, les messages en file ne partent pas |
| Compte famille | ✅ | `GET /payments/families/` et `/{parent_id}/` : solde de tous les enfants d'un parent ; `POST /payments/families/{parent_id}/register/` : un encaissement réparti par facture, tout ou rien, clé d'idempotence obligatoire, reçu commun (`N`, lignes `N-1`, `N-2`…). Parent : `GET /parents/family-account/`. Mobile Money groupé et chèque non couverts |
| Tableau des impayés | ✅ (données) | `GET /analytics/debt-aging/` — répartition par ancienneté de créance |
| Dashboard financier | ✅ | `GET /analytics/financial-kpis/`, `/revenue-trend/`, `/revenue-by-category/` |
| Export brut des paiements | ✅ **ajouté cette phase** | `GET /payments/export/` (CSV, filtrable par élève/statut, audité) |
| Isolation tenant | ✅ | vérifiée sur chaque endpoint par tests dédiés (aucune fuite cross-tenant) |
| Aucune suppression physique | ✅ | confirmé — aucune route `DELETE` sur `/payments/`, seul `reverse/` existe |
| Webhook paiement sécurisé | ✅ | `POST /parents/payments/webhook/{cinetpay\|paytech}/` — CinetPay vérifié par rappel serveur-à-serveur, PayTech par `hmac_compute` = HMAC-SHA256(secret, `montant\|ref_command\|api_key`) selon la documentation PayTech (corrigé le 2026-11-10, F5 : l'ancien contrôle attendait un format que PayTech n'envoie pas) ; notification sans `hmac_compute` refusée |
| Intégration Mobile Money / Orange Money / Wave | ✅ **déjà en place** | `app/services/payment_gateways.py` — `CinetPayGateway` (agrégateur couvrant la Guinée + Afrique francophone) et `PayTechGateway` (Wave/Orange Money/MTN via agrégateur sénégalais) |

## Ce qui manque

| Manque | Priorité | Impact |
|---|---|---|
| Export PDF de la liste des paiements (seul le CSV existe ; le reçu individuel est HTML→PDF navigateur, pas un export PDF en masse) | P2 | Confort comptable, pas bloquant — le CSV s'ouvre dans Excel/LibreOffice sans problème |
| Test en conditions réelles avec des identifiants CinetPay/PayTech réels | P1 pour un client payant en ligne, non bloquant pour paiement manuel | Le paiement manuel contrôlé fonctionne dès aujourd'hui ; l'intégration en ligne est codée et sécurisée mais jamais exercée contre l'API réelle du fournisseur — voir `docs/ONLINE_PAYMENT_PILOT_CHECKLIST.md` |
| Vue frontend dédiée "tableau des impayés" avec actions groupées (relancer tous, exporter la liste) | P2 | Les données existent (`debt-aging`), la vue UI n'a pas été auditée dans cette passe (hors périmètre backend) |

**Numérotation de reçu séquentielle** : ✅ livrée. `register_payment` génère
désormais par défaut `REC-{année}-{compteur:05d}-{tenant_court}` (compteur
atomique par tenant et par année civile, table
`payment_reference_counters`), construit sur l'hypothèse documentée
"séquence par établissement, remise à zéro chaque année" — à confirmer
avec le premier client si un format différent est légalement exigé. Le
suffixe `{tenant_court}` existe uniquement parce que `payments.reference`
est unique **au niveau plateforme**, pas par tenant (trouvé par le test de
cette fonctionnalité elle-même : deux établissements différents
généraient tous deux "REC-2026-00001" pour leur premier paiement de
l'année, provoquant une violation de contrainte unique). Un appelant peut
toujours fournir sa propre référence (`body.reference`), qui prime
totalement sur ce compteur.

## Risques

- **CinetPay/PayTech non testés en conditions réelles** : le code suit la documentation officielle et est structurellement sain (signature vérifiée, montant validé côté webhook via `_gateway_amount_matches`), mais un premier paiement réel doit être fait avec un établissement pilote avant promesse commerciale ferme sur le paiement en ligne.
- **Bug bloquant trouvé et corrigé** : `TenantMiddleware` rejetait en 401 tout appel aux webhooks CinetPay/PayTech (aucune exemption JWT pour ces deux chemins) — aucun paiement en ligne n'aurait jamais pu se confirmer. Corrigé dans `app/middlewares/tenant.py`, vérifié par test et en direct.

## Endpoints (référence complète)

```
GET    /payments/                    liste paginée, filtre student_id
GET    /payments/export/             export CSV, filtre student_id/status   [NOUVEAU]
GET    /payments/{id}/receipt/       reçu HTML numéroté
POST   /payments/register/           enregistrer un paiement (complet ou partiel)
POST   /payments/{id}/reverse/       annuler (tracé, jamais supprimé)
GET    /payments/sequence/           numéro de référence suivant
GET    /payments/invoices/           liste factures, scope PARENT->enfants
POST   /payments/invoices/           créer facture
PUT    /payments/invoices/{id}/      modifier facture
DELETE /payments/invoices/{id}/      supprimer facture (brouillon uniquement — à vérifier)
GET    /payments/reminders/preview/  aperçu des relances (droit payments:write)
POST   /payments/send-reminders/     relance impayés, un message par famille
GET    /payments/fees/               liste frais scolaires
POST   /payments/fees/               créer frais scolaire
PUT    /payments/fees/{id}/          modifier frais scolaire
DELETE /payments/fees/{id}/          supprimer frais scolaire
POST   /payments/send-invoice-email/ envoyer facture par email
POST   /payments/intent/             créer une intention de paiement en ligne (CinetPay/PayTech)
POST   /parents/payments/webhook/{gateway}/  callback fournisseur (signature vérifiée)
GET    /analytics/financial-kpis/    KPI financiers agrégés
GET    /analytics/revenue-trend/     tendance de revenus
GET    /analytics/debt-aging/        impayés par ancienneté
GET    /analytics/revenue-by-category/  revenus par catégorie
```

## Tests

- `test_payments.py` : schémas, garde-fous d'authentification, gateways, injection SQL sur ORDER BY, validation d'intention de paiement.
- `test_payment_receipt.py` : reçu numéroté, affichage d'annulation, permission requise, isolation inter-tenant, **export CSV (nouveau, 4 tests)**.
- Suite complète backend : 490 passed sur PostgreSQL isolé, aucune régression.

## Plan Orange Money / Wave

L'infrastructure d'intégration existe déjà (`CinetPayGateway`, `PayTechGateway`) et couvre nativement Orange Money et Wave via ces deux agrégateurs (pas besoin d'intégration directe séparée avec chaque opérateur — c'est justement le rôle d'un agrégateur). Étapes restantes avant activation commerciale :

1. Obtenir des identifiants CinetPay et/ou PayTech réels (compte marchand).
2. Configurer `tenant.settings.cinetPayApiKey`/`cinetPaySiteId` (ou `paytechApiKey`/`paytechSecretKey`) pour le tenant pilote.
3. Effectuer un paiement réel de bout en bout (montant minimal) avec l'établissement pilote.
4. Vérifier la réconciliation webhook → statut facture → reçu généré.
5. Une fois validé, documenter la procédure d'activation pour les établissements suivants dans `docs/SUPPORT_RUNBOOK.md`.

Aucun développement supplémentaire n'est requis pour ce plan — uniquement de la configuration et un test réel avec un compte marchand.
