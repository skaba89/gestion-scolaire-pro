# Checklist — premier paiement en ligne réel (CinetPay / PayTech)

L'intégration Mobile Money / Orange Money / Wave est **déjà codée et
sécurisée** (`app/services/payment_gateways.py` — `CinetPayGateway`,
`PayTechGateway`, signature webhook vérifiée). Elle n'a **jamais été
exercée contre l'API réelle d'un fournisseur**. Ce document n'ajoute pas
de code — c'est la procédure de test à suivre avec un compte marchand réel
avant de vendre "paiement en ligne" comme prêt à un client payant. Voir
aussi `docs/PAYMENTS_READINESS.md` (état général du module paiements).

**Mise à jour** : un vrai bug bloquant a été trouvé et corrigé pendant la
préparation de cette checklist — `TenantMiddleware` n'exemptait pas les
deux chemins webhook de son exigence de JWT, donc **tout appel webhook
CinetPay/PayTech était rejeté en 401** avant même d'atteindre le handler
(qui vérifie l'authenticité lui-même). Corrigé (`app/middlewares/
tenant.py`), vérifié par test et en direct sur la stack Docker. Les
échecs de webhook sont maintenant journalisés dans
`payment_webhook_events`, consultables via
`GET /platform/tenants/{id}/health/`. **Ce correctif doit néanmoins être
re-vérifié contre l'URL réellement déployée** (reverse proxy, CDN, ou
configuration réseau différente pourraient réintroduire un blocage
similaire) avant le premier paiement réel — c'est justement l'objet de
l'étape 6 ci-dessous.

**Mise à jour 2026-11-30 (LOT-02, non déployé)** — le webhook CinetPay ne pouvait créditer
aucun vrai paiement (CINETPAY-STATUS-01) : il lisait un statut absent de la notification. Désormais :

- statut, montant et devise viennent **uniquement** de `/v2/payment/check` ;
- vérification impossible (délai, 5xx, réponse inconnue, identifiants refusés) : **503** et
  événement `error`, pour que l'opérateur puisse renvoyer la notification ;
- facture annulée, solde dépassé, montant ou devise différents : rien n'est crédité, le paiement
  reste `PENDING`, événement `rejected` et alerte e-mail (rapprochement manuel) — PayTech aussi ;
- `cinetPaySecretKey` (facultatif, `tenant.settings`, masqué comme les autres secrets) active le
  contrôle `x-token`. Pas encore de champ à l'écran ;
- montants non entiers refusés avant l'appel à l'opérateur.

Les réponses CinetPay sont **simulées** dans les tests (`test_cinetpay_webhook.py`), d'après la
documentation consultée par extraits. **À vérifier en sandbox** : codes d'attente (623, 662, 663),
statut `REFUSED`, devise renvoyée, calcul du `x-token`, renvoi après un 503.

**Relance automatique (LOT-05, non déployée, désactivée par défaut)** — chaque heure, le worker relit
chez CinetPay les paiements `PENDING` âgés de 15 minutes à 7 jours, pour les seuls établissements
dont `tenant.settings.cinetPayReconciliation` vaut `true`. **À n'activer qu'après la sandbox.**

- Facture annulée, solde dépassé, montant ou devise différents : rien n'est crédité, alerte unique.
- Encaissement saisi par l'établissement sur la facture après l'ouverture du paiement : rien n'est
  crédité, alerte unique (ce pourrait être le même argent). Même contrôle dans les webhooks CinetPay
  et PayTech (PAY-MANUAL-01, non déployé). Le paiement reste `PENDING` : après vérification,
  l'établissement saisit lui-même l'encaissement s'il s'agit d'un second versement.
- Non couverts : PayTech, paiements de plus de 7 jours, et annulation des paiements refusés.
- Bilan de chaque passe dans `jobs` (`reconcile_pending_payments`).

**Double débit (#676, 2026-12-30, non déployé)** — une page de paiement sans confirmation ne libère plus
la facture après 30 minutes. Une nouvelle demande, ou un déblocage par l'établissement, interroge d'abord
l'opérateur (`mobile_money_verification.py`) :

- payé : la facture est créditée ; refusé ou expiré : la facture est libérée ; tout le reste : elle reste
  bloquée jusqu'à une décision motivée dans l'écran Finances ;
- PayTech n'est pas vérifiable, Orange Money ne l'est pas si sa première réponse a été perdue ;
- `tenant.settings.onlinePaymentReconciliation` = `true` ajoute une vérification horaire (CinetPay, Wave,
  Orange Money). Désactivée par défaut, **à n'activer qu'après la sandbox**.

**À vérifier en sandbox** : `REFUSED` et `CANCELLED` définitifs chez CinetPay ; chez Wave, `payment_status`
d'une session expirée jamais payée (non documenté : si c'est `processing`, la facture reste bloquée) ;
`EXPIRED` et `FAILED` définitifs chez Orange Money.

## 1. Variables et compte marchand nécessaires

| Élément | Où | Détail |
|---|---|---|
| Compte marchand CinetPay **ou** PayTech | Externe (CinetPay/PayTech) | Un seul suffit pour le premier test — CinetPay couvre la Guinée, PayTech couvre le Sénégal/Wave/Orange Money via agrégateur |
| `cinetPayApiKey` + `cinetPaySiteId` (si CinetPay) | `tenant.settings` (JSON, via `PATCH /tenants/{id}/` avec `{"settings": {...}}`) | Jamais en variable d'environnement globale — c'est **par tenant**, pas par plateforme (chaque établissement a son propre compte marchand) |
| `paytechApiKey` + `paytechSecretKey` (si PayTech) | `tenant.settings` | Idem, par tenant |
| `BACKEND_URL` | Variable d'environnement backend (`.env`/`.env.docker`) | Doit être l'URL **publiquement accessible** de l'API (pas `localhost`) — le fournisseur doit pouvoir appeler le webhook depuis l'extérieur |
| `FRONTEND_URL` | Variable d'environnement backend | Utilisée pour construire l'URL de retour après paiement |

**Point de vigilance critique** : en local/Docker, `BACKEND_URL=localhost`
ne fonctionnera jamais pour ce test — CinetPay/PayTech ne peuvent pas
appeler un webhook sur `localhost`. Utiliser un tunnel (ngrok ou
équivalent) ou tester directement contre un environnement de staging
accessible publiquement.

## 2. Montant minimal

Utiliser le **plus petit montant accepté par le fournisseur** (souvent
100 GNF / quelques dizaines de FCFA selon CinetPay/PayTech) sur une
facture de test créée spécifiquement pour ce pilote — jamais sur une
facture réelle d'un élève existant.

## 3. Étapes du test de bout en bout

1. **Configurer les identifiants** sur le tenant pilote :
   `PATCH /tenants/{id}/` avec `settings.cinetPayApiKey`/`cinetPaySiteId`
   (ou `paytechApiKey`/`paytechSecretKey`).
2. **Créer une facture de test** (`POST /payments/invoices/`) avec un
   montant minimal.
3. **Créer l'intention de paiement** :
   `POST /payments/intent/?amount=<montant>&method=CINETPAY&invoice_id=<id>`
   (ou `method=PAYTECH`). Vérifier la réponse : `payment_url` doit être une
   vraie URL du fournisseur, pas une erreur 502 ("passerelle indisponible").
4. **Suivre `payment_url` manuellement** (navigateur) et compléter le
   paiement côté fournisseur avec un moyen de paiement de test réel
   (Mobile Money réel, montant minimal).
5. **Vérifier la création du paiement `PENDING`** en base
   (`SELECT * FROM payments WHERE reference = '<transaction_id>'`) —
   il doit exister **avant** la confirmation webhook (créé à l'étape 3).
6. **Vérifier la réception du webhook** :
   `POST /parents/payments/webhook/cinetpay/` (ou `/paytech/`) — surveiller
   les logs serveur (`logger.info("CinetPay webhook received: ...")`).
7. **Vérifier la mise à jour de la facture** : `invoices.status` et
   `invoices.paid_amount` doivent refléter le paiement confirmé.
8. **Vérifier le reçu** : `GET /payments/{id}/receipt/` doit maintenant
   afficher un reçu numéroté pour ce paiement.
9. **Vérifier l'audit log** : une entrée `INITIATE_PAYMENT` (créée à
   l'étape 3) doit exister avec `resource_id` = l'id du paiement, et le
   webhook confirmé doit être visible dans les logs serveur.
10. **Rollback / erreur** : tester un cas d'échec délibéré (mauvais
    montant, webhook falsifié) et vérifier que :
    - `gw.verify_webhook(...)` rejette bien la requête (`{"status":
      "rejected", "reason": "verification failed"}`),
    - la facture **n'est jamais marquée payée** sur un webhook non vérifié,
    - le paiement reste `PENDING` (pas de suppression, pas de statut
      `COMPLETED` erroné) — cohérent avec la règle absolue du projet
      "ne jamais supprimer, toujours tracer".

## 4. Ce qui EST couvert / persisté aujourd'hui (mise à jour)

- **Chaque appel webhook CinetPay/PayTech est journalisé en base**, quel
  que soit son résultat (`confirmed`/`rejected`/`ignored`/`processed`),
  dans la table `payment_webhook_events`. Ce n'est plus seulement un
  `logger.warning()` non interrogeable — les colonnes persistées sont :
  `tenant_id`, `gateway` (`cinetpay`/`paytech`), `transaction_id`,
  `outcome`, `reason` (raison courte, jamais le payload brut — qui peut
  contenir des données payeur), `created_at`. Consultable via
  `GET /platform/tenants/{id}/health/` (`last_failed_payment_webhook`
  pour le dernier échec ; `last_failed_payment_webhook_note` reste
  renseigné uniquement quand aucun échec n'a encore été enregistré pour
  ce tenant). Voir `app/models/payment_webhook_event.py` et
  `backend/tests/test_payment_webhook_events.py`.
- **Numérotation de reçu séquentielle** — livrée : `REC-{année}-
  {compteur:05d}-{tenant_court}`, compteur atomique par tenant et par
  année civile (table `payment_reference_counters`). Un appelant peut
  toujours fournir sa propre référence, qui prime sur ce compteur. Voir
  `docs/PAYMENTS_READINESS.md` pour le détail et l'hypothèse assumée
  (remise à zéro annuelle — à confirmer avec le premier client si un
  format différent est légalement exigé).

## 5. Ce qui n'est TOUJOURS PAS couvert par ce test

- Ce test de bout en bout doit être **exécuté au moins une fois contre un
  compte marchand réel** — rien ci-dessus ne remplace ce test réel, qui
  reste le seul moyen de vérifier que `BACKEND_URL` est bien
  publiquement accessible depuis CinetPay/PayTech en conditions réelles.

## 6. Verdict attendu à l'issue de ce test

- ✅ Si les 10 étapes passent : le paiement en ligne peut être promis
  comme "prêt" au premier client payant en ligne.
- ❌ Si le webhook n'arrive jamais (souvent un problème de `BACKEND_URL`
  non public, pas un bug du code) : corriger l'infrastructure réseau
  avant de reconsidérer le code.
- ⚠️ Si le paiement se confirme mais le reçu n'apparaît pas : bug réel à
  corriger avant toute promesse commerciale — ouvrir un P1.

## 7. Connexions directes Wave et Orange Money (2026-12-07)

En plus de CinetPay et PayTech, conservés, un établissement peut encaisser
directement sur son propre compte Wave Business ou son compte marchand Orange
Money (Guinée en GNF ; Côte d'Ivoire, Sénégal, Mali, Burkina Faso, Niger,
Guinée-Bissau en XOF). Code : `WaveGateway` et `OrangeMoneyGateway` dans
`backend/app/services/payment_gateways.py`, même initiation idempotente que
CinetPay/PayTech (`mobile_money_initiation.py`).

### Comptes à ouvrir (hors plateforme)

| Opérateur | Démarche | Éléments à saisir dans Paramètres → Finances |
|---|---|---|
| Wave | Compte **Wave Business**, accès API demandé à Wave | Clé API, secret de webhook |
| Orange Money | Compte **marchand Orange Money** auprès d'Orange du pays, puis application sur developer.orange.com abonnée à « Orange Money Web Payment » | Client ID, client secret, clé marchand, pays |

À confirmer auprès de chaque opérateur avant tout engagement : disponibilité de
l'API dans le pays, devise acceptée (GNF pour Wave non confirmée par la
documentation publique), frais et délai d'ouverture.

### Garde-fous

| Élément | Comportement |
|---|---|
| `ORANGE_MONEY_ENV` | `test` par défaut : URL « dev » d'Orange et monnaie fictive OUV, aucun débit réel. `prod` seulement après recette et accord explicite. |
| `WAVE_ENABLED` | `false` par défaut : la documentation publique de Wave ne décrit pas d'environnement de test ; tant que la variable n'est pas `true`, aucune initiation Wave n'est possible, même avec des clés saisies. |
| Webhook Wave | `/api/v1/parents/payments/webhook/wave/`, à déclarer dans le portail Wave Business avec la stratégie « signature ». Corps brut signé `Wave-Signature` (HMAC-SHA256, horodatage ± 5 min) ; sans secret, toute notification est refusée. |
| Notification Orange Money | `/api/v1/parents/payments/webhook/orange-money/?ref=OM-…` (URL transmise automatiquement). Le corps n'est jamais cru : le statut est relu chez Orange (`transactionstatus`) pour la commande, le montant attendu et le `pay_token`. Orange injoignable : 503, Orange renvoie la notification. |
| Secrets | `waveApiKey`, `waveWebhookSecret`, `orangeMoneyClientId`, `orangeMoneyClientSecret`, `orangeMoneyMerchantKey` retirés des réglages pour tout compte sans `settings:write`. |
| Relance des paiements restés en attente | **Non couverte** pour Wave et Orange Money (la relance existante ne concerne que CinetPay, désactivée par défaut). Une notification perdue demande un rapprochement manuel. |

### Recette avant le premier encaissement réel

1. Orange Money : `ORANGE_MONEY_ENV=test`, identifiants de l'application de
   développement, paiement d'une facture fictive de bout en bout (monnaie OUV),
   notification reçue, facture créditée une seule fois, notification rejouée
   sans second crédit.
2. Wave : après accord, `WAVE_ENABLED=true` sur une plateforme de recette,
   paiement réel du montant minimal sur une facture fictive, webhook signé reçu,
   facture créditée une seule fois.
3. Puis seulement : `ORANGE_MONEY_ENV=prod` / `WAVE_ENABLED=true` en production,
   décision P0-E du mainteneur.
