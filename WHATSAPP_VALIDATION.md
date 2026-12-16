# F10 — Validation réelle des notifications WhatsApp

Date : 2026-12-15
Branche : `final99-phase2/f10-whatsapp-notifications`
Environnement : PostgreSQL 16 jetable local (`gsp_f10_test`), migrations Alembic appliquées jusqu'à `20261214_0004` (toutes réussies), backend Python 3.13 / FastAPI, venv dédié.

## Constat principal

**Une intégration WhatsApp complète existe déjà dans ce dépôt** (historique issu de branches mergées `c02-wa-01-whatsapp-retry-tests`, `c02-wa-02-whatsapp-idempotency`, `fix/p0-whatsapp-webhook-tenant`). Ce chantier F10 n'avait donc pas à créer un nouveau canal — il consiste ici en un audit et une validation réelle de l'existant, sans développement d'un canal actif supplémentaire, conformément à la consigne de prudence.

Fichiers clés :
- `backend/app/services/whatsapp_service.py` — envoi de template/texte, suivi des `NotificationEvent`, traitement webhook (statuts + messages entrants).
- `backend/app/services/notifications.py` — `WhatsAppSender` (client Meta Cloud API), `NotificationService` (orchestrateur multi-canal WhatsApp → Push → SMS → Email).
- `backend/app/api/v1/endpoints/core/whatsapp_webhook.py`, `core/notifications.py`, `finance/payments.py`, `operational/communication.py` — endpoints HTTP.
- `docs/WHATSAPP_NOTIFICATIONS.md` — doc produit existante.

## 1. Provider configurable, aucun numéro réel en dur

- Le token et le phone_id Meta sont lus depuis `tenant_settings.get("whatsappAccessToken")` / `whatsappPhoneId`, **stockés en base par établissement** (voir `backend/app/api/v1/endpoints/core/tenants.py:359`, `core/notifications.py:278-318`), jamais en variable globale ni en dur dans le code.
- Recherche exhaustive de numéros en dur (`grep -rE "\+22[0-9]..."` etc.) dans `backend/app` hors tests :
  - `backend/app/services/notifications.py:18` — un numéro `+221771234567` figure **uniquement dans un docstring d'exemple d'usage** (jamais exécuté).
  - `backend/app/api/v1/endpoints/core/imports.py` — des numéros `+224620000...` figurent dans des **gabarits d'exemple de modèle CSV à importer** (données d'exemple visibles par l'utilisateur pour remplir son propre fichier), pas des cibles d'envoi.
  - Aucun numéro codé en dur n'est utilisé comme destinataire réel d'un envoi WhatsApp dans le code applicatif.
- Dans les tests (`backend/tests/*whatsapp*`), tous les numéros utilisés sont des numéros fictifs de test (`+224600000xxx`, `+224620000xxx`, plages 555 nord-américaines réservées à la fiction, etc.).

## 2. Garde-fous contre un envoi réel accidentel

- **Aucun appel réseau n'est fait sans configuration explicite** : `send_whatsapp_template` et `send_text_message` vérifient `token`/`phone_id` avant toute tentative ; si absents → échec immédiat (`mark_event_failed`), **sans appel HTTP**. Vérifié ci-dessous (scénario 3).
- Le seul point d'appel réseau sortant est `WhatsAppSender._post_message` → `httpx.post(f"{BASE_URL}/{phone_id}/messages", ...)` vers `graph.facebook.com`, exécuté uniquement si un token/phone_id est configuré pour le tenant courant.
- Tous les tests existants (`test_whatsapp_service.py`, `test_whatsapp_jobs.py`, etc. — 95 à 97 tests selon l'ordre, 2 skip) **monkeypatchent systématiquement `WhatsAppSender.send_smart_full`/`send_text_full`** : aucun test n'effectue de requête HTTP réelle.
- Les statuts entrants (DELIVERED/READ/FAILED) ne sont appliqués que via `provider_message_id` exact (pas de wildcard), limitant les effets d'un rejeu de webhook.

## 3. Test réel effectué (environnement isolé, destinataire fictif)

Script exécuté : `/tmp/gsp-f10-venv/f10_validation_run.py` (hors dépôt, scratch), contre PostgreSQL 16 réel (`gsp_f10_test`), en isolant la seule couche HTTP (`httpx.post`), jamais la logique métier.

Numéro utilisé : `224600000099` — préfixe `224600000xx` déjà présent comme numéro fictif dans les fixtures de test existantes du dépôt (jamais inventé pour l'occasion).

Résultats (exécution réelle, logs complets disponibles) :
```
[OK] scenario_success: status=SENT provider_message_id=wamid.FAKE.5ed65668a18a4df8b3508ac5c4d85c8f recipient_phone(masked)=2246******99
[OK] scenario_provider_failure: status=FAILED error_reason={'message': 'Simulated provider outage (test F10)'}
[OK] scenario_not_configured: status=FAILED error_reason=WhatsApp non configuré pour cet établissement real_http_calls_attempted=0
=== F10 validation: 3/3 scénarios réussis, 0 appel réseau réel effectué ===
```
- Scénario 1 (succès) : déclenchement `send_whatsapp_template` (template `payment_reminder`), formatage des variables, `httpx.post` simulé (pas de réseau réel, assertion que l'URL cible `graph.facebook.com` et que le payload contient bien le numéro fictif), statut final `SENT` avec `provider_message_id` enregistré, téléphone stocké masqué en base (`2246******99`).
- Scénario 2 (échec fournisseur) : réponse HTTP 500 simulée → statut `FAILED`, `error_reason` rempli, aucune exception non gérée.
- Scénario 3 (non configuré) : `tenant_settings={}` → `WhatsAppSender._post_message` est remplacé par une fonction qui lève une erreur s'il est appelé — **jamais appelé** (`real_http_calls_attempted=0`), confirmant qu'aucune tentative réseau n'a lieu sans configuration.

Suite de tests existante relancée dans cet environnement réel (PostgreSQL 16 jetable, migrations appliquées) :
```
backend/tests/test_whatsapp_service.py
backend/tests/test_whatsapp_jobs.py
backend/tests/test_whatsapp_reply.py
backend/tests/test_whatsapp_webhook.py
backend/tests/test_whatsapp_messages.py
backend/tests/test_whatsapp_threads_list.py
backend/tests/test_whatsapp_absence_grade_bulletin_jobs.py
backend/tests/test_payment_reminder_whatsapp_enqueue.py
backend/tests/test_communication_whatsapp_tracking.py
→ 95-97 passed, 2 skipped (selon ordre de collecte), 0 échec.
```

## 4. Ce qui reste à faire (honnête, non fait ici)

- Pas de garde-fou **applicatif explicite** de type "liste blanche de préfixes de test" empêchant un futur développeur d'envoyer vers un vrai numéro en environnement de dev/staging si un token Meta de test y était configuré par erreur. Aujourd'hui la seule protection est l'absence de token configuré par défaut — c'est suffisant pour empêcher un envoi accidentel sans configuration, mais **n'empêche pas** un envoi réel si un vrai token de production était involontairement renseigné en environnement de test. Recommandation pour un futur chantier : ajouter un flag d'environnement (`WHATSAPP_SANDBOX_MODE=true`) qui refuse tout envoi vers un numéro ne commençant pas par un préfixe de test déclaré, en dev/staging.
- Pas de revue des quotas Meta (1000 conversations gratuites/mois) ni de test de charge sur l'envoi WhatsApp — hors périmètre de ce chantier.
- Ce rapport ne couvre pas une éventuelle intégration Twilio (absente du code : aucune occurrence de "twilio" trouvée).
- Aucun appel réel vers l'API Meta n'a été fait par cette validation (ni par les tests existants) — ce qui est voulu, mais signifie que la validation **ne prouve pas** le comportement du vrai fournisseur Meta en production, seulement la logique applicative autour de lui.

## Conclusion

L'intégration WhatsApp existante est saine : provider configurable par tenant (jamais en dur), aucun numéro réel codé en dur comme destinataire, échec propre et sans appel réseau quand la config manque, et comportement vérifié réellement (DB PostgreSQL 16, flux complet, 3 scénarios) avec un numéro fictif déjà utilisé dans les fixtures du dépôt. Aucun envoi réel n'a été effectué à aucun moment de ce chantier.
