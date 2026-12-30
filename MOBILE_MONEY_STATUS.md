# État Mobile Money (F09) — Rapport honnête, mode bac à sable uniquement

Date : 2026-12-15. Session : `/tmp/gsp-f09` (worktree isolé), branche
`final99-phase2/f09-mobile-money-sandbox`, dépôt `skaba89/gestion-scolaire-pro`.

**Aucun appel réseau réel vers un fournisseur Mobile Money n'a été effectué.**
Aucune clé API réelle n'a été saisie ni utilisée dans cette session.

## 1. Ce qui est déjà intégré (code existant, non redéveloppé)

Fichiers clés :
- `backend/app/services/payment_gateways.py` — 4 fournisseurs : **CinetPay**
  (agrégateur, GN/CI/SN/ML/BF/TG…), **PayTech** (agrégateur sénégalais : Wave,
  Orange Money, MTN), **Wave** (connexion directe), **Orange Money**
  (connexion directe, API Web Payment).
- `backend/app/services/mobile_money_initiation.py` — initiation idempotente
  (P0 Mobile Money, plan du 2026-12-07).
- `backend/app/services/payment_reconciliation.py` — relance/rapprochement.
- `backend/app/models/payment_initiation.py` — table dédiée, index unique
  partiel `ux_payment_initiations_active_invoice` (au plus une initiation
  active par facture).
- Migration Alembic `20261207_0001` « Réservation durable des initiations
  Mobile Money (P0 Mobile Money) » — déjà en place, appliquée avec succès
  dans mon environnement PostgreSQL 16 jetable (voir §3).

PR/branches ouvertes vérifiées via `gh api repos/skaba89/gestion-scolaire-pro/pulls?state=open` :
seule la PR #784 (chantier F19, pack OVH, aucun rapport avec Mobile Money)
était ouverte. Aucune branche ni PR "mobile-money"/"f09" en cours ailleurs —
pas de doublon créé.

## 2. Mode sandbox confirmé — aucun risque de transaction réelle

- `PAYTECH_ENV` (défaut **"test"**) et `ORANGE_MONEY_ENV` (défaut **"test"**) :
  toute autre valeur que "test"/"prod" fait refuser le démarrage
  (`app/core/config.py`, validators `_validate_paytech_env` /
  `_validate_orange_money_env`).
- `WAVE_ENABLED` (défaut **False**) : aucune initiation Wave possible tant
  que ce n'est pas explicitement activé, même si des clés sont saisies.
- Orange Money en mode "test" : chemin d'URL forcé sur `/dev` et devise
  fictive **OUV** (`SANDBOX_PATH`, `SANDBOX_CURRENCY` dans
  `payment_gateways.py`), jamais le pays réel ni une devise réelle.
- CinetPay/PayTech/Wave distinguent test/prod par les **clés API**
  fournies par l'établissement (pas par l'URL) — comme documenté dans le
  code (liens vers la documentation officielle de chaque fournisseur, lus
  le 2026-12-07). **Aucune clé n'étant configurée dans cette session
  (aucune variable d'environnement de clé fournisseur définie), aucun
  appel sortant n'était même possible.**
- Les URLs de production (`api-checkout.cinetpay.com`, `paytech.sn`,
  `api.wave.com`, `api.orange.com`) apparaissent en dur dans le code — je
  **n'ai appelé aucune d'entre elles**, conformément à la consigne : tout
  appel HTTP sortant dans les tests est intercepté via
  `monkeypatch.setattr(gateways.httpx, "post", ...)` (confirmé en lisant
  chaque fichier de test avant exécution).

## 3. Environnement réel monté et tests réellement exécutés

- PostgreSQL 16 local (`postgresql://127.0.0.1:5432/gsp_f09_test`, base
  jetable créée puis supprimable, rôle dédié `gsp_f09_role` isolé de
  l'utilisateur `postgres` par défaut).
- `alembic upgrade head` exécuté avec succès de la première migration
  jusqu'à `20261214_0004` (dernière tête), migration Mobile Money
  `20261207_0001` comprise, sans erreur.
- Suite de tests réellement lancée (pas de simulation du résultat) :

  ```
  pytest tests/ -k "payment or mobile_money or gateway or reconcil or receipt or dsig_gateway"
  → 483 passed, 4573 deselected, 37 warnings (119.76s)
  ```

  et en ciblé (deux exécutions consécutives, pour écarter la flakiness
  d'environnement rencontrée — un service d'arrière-plan du bac à sable a
  réinitialisé le mot de passe du rôle `postgres` par défaut pendant le
  travail ; résolu en utilisant un rôle Postgres dédié) :

  ```
  pytest tests/test_mobile_money_initiation.py tests/test_wave_orange_money_gateways.py \
         tests/test_mobile_money_provider_failure_contract.py \
         tests/test_payment_webhook_idempotence_postgres.py \
         tests/test_payment_webhook_events.py tests/test_payment_reconciliation.py \
         tests/test_payment_receipt.py
  → 144 passed (deux exécutions successives, 0 échec)
  ```

### Cycle complet vérifié (initiation → webhook simulé → réconciliation → statut)

Avec preuve dans les tests déjà présents, exécutés réellement :
- `test_mobile_money_initiation.py` : initiation réserve d'abord en base
  (`RESERVED`), appelle ensuite l'opérateur simulé (`httpx.post` remplacé),
  gère timeout/coupure réseau en état `UNCERTAIN` (jamais `FAILED` à tort).
- `test_payment_webhook_events.py` / `test_payment_webhook_idempotence_postgres.py` :
  webhook de confirmation simulé, rejoué deux fois **simultanément** sous
  PostgreSQL réel (`threading`, verrous réels) → un seul crédit de facture
  (`test_simultaneous_duplicate_notifications_credit_the_invoice_once`, et
  `TestConcurrency` dans `test_mobile_money_initiation.py` : 20 initiations
  simultanées → un seul appel opérateur / une seule réservation active).
- `test_payment_reconciliation.py` : relance qui rapproche un paiement
  confirmé tardivement sans dépasser le reste à payer de la facture.
- `test_mobile_money_provider_failure_contract.py`,
  `test_wave_orange_money_gateways.py` : échecs/timeouts opérateur
  explicitement couverts (délai dépassé, 4xx/5xx, réponse illisible,
  jeton OAuth expiré pour Orange Money) → `uncertain=True` ou refus net,
  jamais un état incohérent.

### Idempotence — preuve

- Clé d'idempotence HTTP rejouée à l'identique → même état renvoyé, pas de
  nouvelle initiation ; contenu différent sous la même clé → 409.
- Index unique partiel en base (`ux_payment_initiations_active_invoice`) :
  la garantie n'est pas seulement applicative, elle est imposée par
  PostgreSQL — vérifié par les tests de concurrence réelle (20 threads
  simultanés) ci-dessus, exécutés sur PostgreSQL 16, pas SQLite.

## 4. Défauts trouvés

**Aucun défaut réel identifié** après lecture du code et exécution complète
de la suite de tests existante (483 tests) sur PostgreSQL 16 réel, y compris
les scénarios de concurrence et d'idempotence. Aucun correctif n'a donc été
nécessaire ; aucune preuve n'a été fabriquée — le statut ci-dessus reflète
exactement ce que les tests ont montré, deux exécutions à l'appui.

## 5. Ce qu'il resterait à faire avant une vraie bascule en production

(Rien de ceci n'a été fait ici — bascule jamais réalisée dans ce travail.)

1. **Provisionner de vraies clés de test fournisseur** (sandbox CinetPay,
   sandbox PayTech, compte développeur Orange "dev") pour valider un
   aller-retour réel contre l'environnement de test officiel de chaque
   fournisseur — aujourd'hui seul `httpx.post` est simulé en local.
2. **Test de bout en bout contre le vrai sandbox Orange Money** (`/dev`,
   devise OUV) une fois des identifiants Orange Developer obtenus, pour
   confirmer le format exact des réponses au-delà de ce que documente
   l'API publique.
3. **Procédure de rotation et de stockage des clés prod** (secrets
   Key Vault / variables d'environnement Azure) avant d'activer
   `PAYTECH_ENV=prod`, `ORANGE_MONEY_ENV=prod` ou `WAVE_ENABLED=true` en
   production — hors périmètre de ce chantier bac à sable.
4. **Validation manuelle avec un vrai téléphone/opérateur** en Guinée
   (recette terrain) avant toute ouverture aux parents en production :
   aucun test automatisé ne remplace un paiement réel supervisé.
5. **Alerting opérationnel** sur les initiations restées `UNCERTAIN` au-delà
   de 30 min. **Mise à jour 2026-12-30 (#676)** : le délai seul ne libère plus
   la facture (risque de double débit). L'écran Finances liste ces paiements ;
   l'établissement vérifie chez l'opérateur puis débloque avec un motif.
   Aucune alerte par e-mail pour l'instant.

## Conclusion

L'intégration Mobile Money P0 existante est solide et déjà testée pour
l'idempotence et la gestion d'échec/timeout, vérifié ici par une exécution
réelle (pas simulée) sur PostgreSQL 16, avec zéro appel réseau vers un
fournisseur réel. Aucune régression introduite, aucun doublon créé.
