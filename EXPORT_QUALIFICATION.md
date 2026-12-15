# F03 — Qualification des exports (PDF / CSV / listes)

Chantier FINAL99 Phase 2, workstream **P05 Exports** (`docs/readiness/final99/WORKSTREAMS.md`).
Méthode : exécution réelle contre une instance PostgreSQL 16 locale (service système, pas SQLite),
backend démarré réellement (`uvicorn`), appels HTTP réels, fichiers produits relus avec `csv`/`openpyxl`
en Python pour vérifier qu'ils sont bien formés. Aucune preuve recopiée d'une lecture de code.

Périmètre : exports en masse / listes / rapports (bulletins par lot, listes d'élèves, relevés
financiers). **Hors périmètre, non touché** : génération du reçu PDF individuel par paiement
(`app/api/v1/endpoints/finance/payments.py::get_payment_receipt`, périmètre F08).

## Environnement de test

- PostgreSQL 16 (`service postgresql`, déjà actif), base dédiée `f03_export_test`, rôle `f03_app`
  (`BYPASSRLS` requis pour exécuter les migrations — voir `docs/runbooks/appservice-migrations.md`,
  attendu : l'app log un avertissement `CRITICAL` au démarrage sur ce rôle, normal hors contexte
  d'audit RLS).
- `alembic upgrade head` : la chaîne complète des migrations s'applique sans erreur sur base neuve.
- Backend démarré réellement (`uvicorn app.main:app`), pas de mock.
- Jeu de données réaliste créé par script (non commité) : 1 tenant, **400 élèves**, **400 factures**
  (statuts répartis OVERDUE/PAID/PARTIAL/PENDING), **100 paiements**.

## Exports existants — testés réellement

| Export | Endpoint | Testé avec | Résultat |
|---|---|---|---|
| Paiements (CSV) | `GET /api/v1/payments/export/` | 100 paiements réels | 200 OK, 101 lignes (header + 100), 9 colonnes cohérentes sur toutes les lignes, BOM UTF-8 présent, ouvert et validé par le module `csv` Python |
| Rapport ministériel (CSV, incl. liste nominative des élèves par niveau/classe) | `GET /api/v1/analytics/ministry-export/csv/` | 400 élèves | 200 OK, 431 lignes, 5 sections (KPI, effectifs, assiduité, finances, liste élèves), BOM présent, aucune erreur |
| Bulletin élève (PDF, WeasyPrint) | `POST /school-life/generate-report-card/pdf/` | lecture de code uniquement (hors volume testé dans cette session — dépend de notes réelles par élève, hors du jeu de données ci-dessus) | Non re-testé ici : déjà couvert par `_pdf_attachment_disposition`, garde SSRF (`get_weasyprint_safe_url_fetcher`), nom de fichier translittéré — code de qualité, aucun défaut identifié à la lecture |
| Export RGPD (JSON, données personnelles) | `GET /data-rights/export/` | hors périmètre (export individuel, pas une liste de masse) | non retesté, déjà couvert par son propre audit (Axe B6) |

Les 41 tests existants de neutralisation de formules CSV (`tests/test_csv_exports_formulas.py`,
CSV-EXPORTS-01) passent intégralement sur PostgreSQL réel (`41 passed`).

## Lacune trouvée et corrigée

**Aucun export n'existait pour la liste des factures — en particulier les impayés.** `GET
/api/v1/payments/invoices/` expose déjà un filtre `status` (le même que `list_payments`), mais
contrairement aux paiements (`/payments/export/`), il n'y avait pas de pendant `/invoices/export/`.
C'est le cas métier à fort enjeu explicitement visé par cette mission (relance, comptabilité,
reporting des impayés) qui manquait.

**Ajouté** : `GET /api/v1/payments/invoices/export/` (`?student_id=`, `?status=`), même patron que
`export_payments_csv` déjà en production :
- même portée tenant / parent (`parent_student_filter`) / cycle (`student_scope_and`) — un PARENT
  n'exporte que les factures de ses enfants, un enseignant à périmètre restreint reste hors scope ;
- `csv_safe()` sur chaque champ texte (CSV-EXPORTS-01) ;
- plafond de 5000 lignes (même limite que l'export paiements) ;
- BOM UTF-8, `Content-Disposition` daté, `log_audit(action="EXPORT_INVOICES", ...)` ;
- colonne `solde_du` calculée (`montant_total - montant_paye`) pour que l'export réponde
  directement au besoin « liste des impayés » sans recalcul côté tableur.

Changement ciblé : aucune nouvelle logique de portée introduite, aucun refactor du reste du fichier
`payments.py`.

### Preuve d'exécution réelle (pas une lecture de code)

Contre le jeu de données de 400 factures (100 OVERDUE) :

```
GET /api/v1/payments/invoices/export/           → 200 OK, 401 lignes (header + 400)
GET /api/v1/payments/invoices/export/?status=OVERDUE → 200 OK, 101 lignes (header + 100)
```

Fichiers relus avec le module `csv` Python (`DictReader`, encodage `utf-8-sig`) :
- 400 lignes bien formées, 10 colonnes identiques sur chaque ligne ;
- filtre `status=OVERDUE` : 100/100 lignes ont `statut == "OVERDUE"` et `solde_du == montant_total`
  (aucun paiement partiel mélangé) ;
- aucune exception, aucun timeout (requête < 100 ms sur ce volume).

### Tests pytest réels ajoutés (`backend/tests/test_invoices_export.py`)

15 tests, exécutés sur PostgreSQL réel (`15 passed`) :
- neutralisation des formules CSV sur 10 charges utiles (même règle CSV-EXPORTS-01 que les
  exports existants) ;
- fichier bien formé (BOM, en-têtes, nombre de colonnes) ;
- filtre `status=OVERDUE` exact ;
- **volume réaliste : 300 factures exportées en un seul appel, 300 lignes obtenues** ;
- isolation stricte entre tenants (aucune facture de l'école B dans l'export de l'école A) ;
- permission requise (`payments:read` — un `STUDENT` reçoit 403).

Suite complète rejouée sans régression : `test_invoices_export.py`, `test_csv_exports_formulas.py`,
`test_payment_receipt.py`, `test_invoice_alias.py`, `test_invoice_alias_business_rules.py` →
**73 passed**.

## Ce qui reste à industrialiser (hors de cette PR, scope à part)

1. **Notes par classe (CSV)** — aucun export n'existe sur `academic/grades.py` (seulement
   `GET /`, `/history/`, `/student/{id}/average/`). `GET /school-life/report-cards/class-summary/`
   calcule déjà moyennes/rangs par classe en JSON (réutilisable comme base d'un futur export CSV),
   mais il n'y a pas de route CSV dédiée. Non ajouté dans cette PR : périmètre pédagogique distinct
   des paiements/factures, mérite sa propre revue de portée (qui peut exporter les notes de quelle
   classe) plutôt qu'un ajout précipité.
2. **Registre des présences (CSV)** — aucun export n'existe sur `academic/attendance.py`
   (seulement `GET /`, `/stats/`). Même remarque : à faire avec une revue dédiée des permissions
   (TEACHER à périmètre restreint, DEPARTMENT, etc.), pas dans ce changement ciblé.
3. **Génération asynchrone pour les très gros volumes** — c'est la suite documentée du workstream
   P05 (`WORKSTREAMS.md` : « génération asynchrone des gros volumes »). Tous les exports actuels
   (paiements, factures, rapport ministériel) sont synchrones avec un plafond dur (5000 lignes) :
   suffisant pour l'établissement testé ici (quelques centaines de lignes, < 100 ms), mais un tenant
   à très fort volume dépassant 5000 lignes n'a aujourd'hui aucun mécanisme de file d'attente
   (`app/core/jobs.py` / workers ARQ existent déjà pour d'autres besoins et seraient le point de
   départ naturel). Non construit ici : nécessite son propre test de charge, hors de ce qui a pu
   être qualifié dans cette session.
4. **Export XLSX** — aucune dépendance `openpyxl`/équivalent n'est présente dans
   `backend/requirements.txt` ; tous les exports actuels sont CSV (lisible par Excel via BOM UTF-8)
   ou PDF (bulletins, WeasyPrint). Si un format XLSX natif (feuilles multiples, mise en forme) est
   un besoin réel, c'est un chantier à part (nouvelle dépendance à auditer).

## Conclusion

P05 passe de « audité en partie » à : deux exports financiers existants qualifiés avec preuves
réelles (volume, format, neutralisation de formules), une lacune métier à fort enjeu (impayés)
comblée et testée dans les mêmes conditions. Les deux autres cas à fort enjeu nommés dans la
mission (notes par classe, registre des présences) restent des lacunes réelles et documentées,
volontairement non comblées dans la précipitation faute de revue de portée/permissions dédiée.
L'asynchronisation des gros volumes reste la suite ouverte du workstream P05.
