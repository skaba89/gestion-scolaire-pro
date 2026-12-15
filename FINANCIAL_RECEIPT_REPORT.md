# F08 — Reçu financier PDF, compte famille multi-enfants

## Ce qui existait déjà (vérifié avant tout développement)

- `register_family_payment` (`backend/app/api/v1/endpoints/finance/family_account.py`)
  encaisse déjà un paiement unique réparti sur plusieurs factures/enfants d'une
  même famille, avec un numéro de reçu commun (`receipt_number`), suffixé
  `-1`, `-2`, ... par ligne `payments`. Fonctionnel et testé
  (`tests/test_family_account.py`), mais la réponse est du JSON pur — **aucun
  document n'était produit**.
- `get_payment_receipt` (`backend/app/api/v1/endpoints/finance/payments.py`)
  produit un reçu, mais **par paiement individuel** (un seul enfant), en
  HTML base64 destiné à être imprimé côté navigateur (pas de PDF serveur réel).
- Deux documents officiels (bulletins, attestations) sont déjà rendus en PDF
  réel côté serveur via WeasyPrint (`school_life.py`, `parents.py`), avec un
  garde-fou SSRF partagé (`core/ssrf_protection.py`) — c'est le pattern repris
  ici.
- La migration `20261214_0002_payment_method_check.py` a bien ajouté `CHECK`
  (chèque) à l'énum `paymentmethod`, et `_METHOD_LABELS` dans `payments.py`
  le libellait déjà (« Chèque »). La migration `20261214_0004` convertit les
  montants en `NUMERIC(14,2)`.
- Recherche de doublons sur GitHub : aucune PR ouverte ni branche existante
  contenant « receipt », « recu », « f08 » ou « pdf » (seule PR ouverte au
  moment du audit : #784, F19/OVH, sans rapport).

**Conclusion : la fonctionnalité manquait réellement** (reçu PDF serveur,
multi-enfants, pour l'encaissement famille) — développement, pas doublon.

## Ce qui a été ajouté

Nouvel endpoint, même fichier/router que l'encaissement famille :

```
GET /api/v1/payments/families/{parent_id}/receipt/{receipt_number}/pdf/
```

- Retrouve toutes les lignes `payments` portant ce numéro de reçu
  (`reference = :receipt` OU `reference LIKE :receipt-%`, échappé), restreintes
  aux enfants réellement liés à CE parent dans CE tenant (`parent_students`) —
  jamais une recherche libre par numéro de reçu seul.
- Construit un PDF A4 professionnel via WeasyPrint (même garde-fou SSRF que
  les bulletins) : en-tête établissement (nom, adresse, téléphone), numéro de
  reçu, date, **méthode de paiement** (espèces/virement/mobile money/**chèque**),
  un tableau **par enfant** (nom, n° d'inscription, facture, référence,
  montant), un total, un emplacement signature, et des **mentions légales**
  (nature du document, devise, validité sans signature, à conserver).
- Montants formatés en milliers avec 2 décimales (`NUMERIC(14,2)` déjà en
  base depuis la migration 20261214_0004 ; le total est calculé avec
  `Decimal`, jamais en flottant).
- Vérifications : établissement et parent existants, 404 si le reçu n'existe
  pas ou n'appartient pas à cette famille (pas de fuite inter-familles), 409
  si (ne devrait jamais arriver) les lignes mélangent deux devises.
- `log_audit(..., action="DOWNLOAD_FAMILY_RECEIPT_PDF")` à chaque téléchargement.
- Nom de fichier téléchargé sûr en ASCII (translittération), exact en UTF-8
  via `filename*` — réutilise `_pdf_attachment_disposition` déjà utilisé par
  les bulletins/attestations.

Fichier modifié : `backend/app/api/v1/endpoints/finance/family_account.py`
(+175 lignes ; aucune route existante touchée).

## Preuves (environnement réel : PostgreSQL 16 local, migrations appliquées, backend réellement démarré via TestClient FastAPI)

- `alembic upgrade head` exécuté avec succès sur une base PostgreSQL 16
  dédiée (`schoolflow_f08`), toute la chaîne de migrations jusqu'à
  `20261214_0004` (NUMERIC(14,2)) incluse.
- 4 nouveaux tests pytest réels (`backend/tests/test_family_receipt_pdf.py`),
  exécutés contre PostgreSQL 16 :
  - `test_family_receipt_pdf_covers_every_child_and_exact_amount` : encaisse
    réellement 75 000 GNF (60 000 + 15 000) sur deux enfants via l'API, puis
    télécharge le PDF et vérifie la signature `%PDF-` et une taille > 1000
    octets (pas une simulation).
  - `test_family_receipt_pdf_text_content` : extrait le texte du PDF réel
    avec `pdftotext -layout` et vérifie la présence des deux enfants, des
    montants exacts (60 000 / 15 000 / total 75 000), du libellé « Chèque »
    et du numéro de reçu.
  - `test_family_receipt_pdf_rejects_unknown_receipt` : 404 sur un numéro
    inexistant.
  - `test_family_receipt_pdf_rejects_mixed_up_parent` : 404 si on tente de
    récupérer le reçu d'une famille via l'identifiant d'une AUTRE famille
    (pas de fuite entre familles).
- Résultat : **`4 passed`** (voir sortie pytest complète dans la session).
- Suite de non-régression (82 tests au total, incluant
  `test_family_account.py`, `test_payment_receipt.py`, `test_payments.py`,
  `test_payment_business_rules.py`, `test_crud_payment.py`) : **`82 passed`**,
  aucune régression.
- Extrait réel du PDF généré (`pdftotext -layout`, encaissement de test
  75 000 GNF en chèque) :

  ```
  École Relances                                    Généré le 15/12/2026 13:14
                     Reçu de paiement — Compte famille
    Famille : Parent Fictif
    N° de reçu : REC-2026-00001-12e9d3 · Date d'encaissement : 2026-12-15 · Mode de paiement :
    Chèque
   Enfant     N° d'inscription          Facture      Référence paiement       Montant
   Awa        REG-073181c3-...          F-1ffe9d52   REC-2026-00001-12e9d3-1  60 000,00 GNF
   Fictif
   Binta      REG-57cdb703-...          F-329bab6a   REC-2026-00001-12e9d3-2  15 000,00 GNF
   Fictif
                                          Total encaissé : 75 000,00 GNF
  ```

  Fichier PDF réel : 17 532 octets, signature `%PDF-1.7` confirmée en
  hexadécimal.

## Ce qui reste à faire (hors périmètre de ce chantier)

- **Image de marque de l'établissement** : le reçu n'embarque pas encore le
  logo du tenant (contrairement aux bulletins qui le supportent déjà via
  `logoUrl` dans `settings`). Ajout possible en reprenant exactement le motif
  SSRF-safe déjà en place dans `school_life.py`.
- Pas d'export PDF batch (plusieurs reçus en un seul fichier) — hors besoin
  exprimé (un reçu = un encaissement).
- Pas d'intégration frontend (bouton de téléchargement dans
  `FamilyAccountDialog.tsx`) — ce chantier est volontairement backend/API ;
  le frontend peut consommer l'URL directement.
- Pas de mention RCCM/NIF de l'établissement (le modèle `Tenant` scolaire n'a
  pas ces champs, contrairement au contexte "financement PME" d'un autre
  dépôt — non applicable ici).
