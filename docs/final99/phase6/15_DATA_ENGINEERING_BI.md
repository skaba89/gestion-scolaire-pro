# P609 — Référentiel KPI candidat (Data/BI)

- **Date** : 2026-12-18. **Base** : `origin/main` (`b0dd27ff`), lecture du code uniquement.
- **Référence** : l'inventaire KPI → endpoint → test et les écarts sont dans `docs/final99/phase5/annexes/A3_P503_P509_P510_SUPPLY_CHAIN_DONNEES_BI.md` §C, et ne sont pas recopiés ici.
- **Statut de ce document** : il **propose** des définitions. Les **décisions** reviennent au propriétaire, et si besoin à un responsable pédagogique ou financier d'établissement. Aucune définition n'est appliquée au code. Changer une définition change les chiffres affichés : c'est une décision métier structurante.

## 1. Écarts revérifiés sur `origin/main`

| # | Écart | Preuve | Nouveau ? |
|---|---|---|---|
| K1 | Le taux d'abandon compte `enrollments.status = 'DROPPED'`, alors que l'application écrit `WITHDRAWN`. Il vaut donc **structurellement 0** | `core/analytics.py` (`get_operational_kpis`, `SUM(CASE WHEN status = 'DROPPED' …)`) | Non (A3 P1-1) |
| K2 | Trois définitions d'« impayés » selon l'écran | A3 P2 §2 | Non |
| K3 | `dashboard-kpis` : le commentaire dit « Revenue (Current Month) », mais la requête **n'a aucun filtre de date**. Le chiffre affiché correspond à **toutes les années** | `core/analytics.py`, `get_dashboard_kpis`, bloc « 2. Revenue » | **Oui** |
| K4 | `dashboard-kpis` : la « moyenne » est `AVG(score / max_score * 20)` sur **toutes les notes de toutes les années**, sans coefficient. Ce n'est pas la moyenne d'un bulletin | idem, bloc « 4. Average Grade » | Précisé |
| K5 | `financial-kpis.outstandingByClass` fait la somme de `total_amount - paid_amount` **sans plancher à 0**, alors que `REMAINING_SQL` applique ce plancher. Un trop-perçu réduit donc l'impayé de sa classe | `core/analytics.py`, requête `class_sql` vs `REMAINING_SQL` (l. 25) | **Oui** |
| K6 | Présence : seul `PRESENT` compte comme présent. `LATE` et `EXCUSED` sont comptés comme absents | `models/attendance.py:9` (statuts) ; `operational-kpis`, `dashboard-kpis` | Non (A3) |
| K7 | Montants convertis en `float()` dans les réponses KPI | `float(rev.total …)` | Non (A3 B1 : sans effet pratique en GNF entier) |

## 2. Définitions candidates

Pour chaque KPI, l'option recommandée est en premier. Les autres options sont des alternatives légitimes. Le choix appartient au propriétaire.

### KPI-01 Taux d'abandon (année scolaire)
- **Option A (recommandée)** : élèves dont l'inscription de l'année courante est passée à `WITHDRAWN` **pour un autre motif qu'un transfert**, rapportés aux inscriptions de l'année. Cette option demande un motif de retrait, à vérifier dans le modèle avant toute implémentation.
- Option B : tout `WITHDRAWN`, transferts inclus.
- Option C : statut élève `DROPPED_OUT`.
- Exclusions : inscriptions annulées avant la rentrée (à définir).
- Test d'acceptation : sur un jeu fictif de 10 inscriptions, dont 1 retrait et 1 transfert, l'option A donne 10 %.

### KPI-02 Impayés (montant restant dû)
- **Option A (recommandée)** : somme de `GREATEST(total_amount − paid_amount, 0)` sur les factures **émises** (hors `DRAFT` et `CANCELLED`), toutes échéances confondues, sur le périmètre de l'utilisateur. C'est déjà `REMAINING_SQL` + `ISSUED_SQL`, à **partager** par les quatre endpoints.
- Option B : même calcul, limité aux factures **échues** (`due_date < aujourd'hui`). On parle alors d'« impayés échus » et non d'« encours ».
- Le libellé à l'écran doit dire laquelle des deux options est affichée.
- Test d'acceptation : sur un même jeu de données (avec un `DRAFT`, un trop-perçu et une facture annulée), les quatre endpoints renvoient la même valeur.

### KPI-03 Recouvré et taux de recouvrement
- **Source de vérité (recommandée)** : `SUM(payments)` au statut `COMPLETED`, et non `invoices.paid_amount`, qui est mis à jour à 5 endroits sans contrôle (A3 B5).
- Taux = recouvré ÷ facturé émis, **sur la même période et le même périmètre**. La période par défaut est l'année scolaire courante.
- Prérequis : un rapprochement `paid_amount` ↔ `payments`, avec un écart attendu de 0, exécuté en recette avant toute bascule.

### KPI-04 Taux de présence
- **Option A (recommandée)** : (`PRESENT` + `LATE`) ÷ (total − `EXCUSED`). Un retard est une présence et une absence justifiée sort du dénominateur.
- Option B : comportement actuel (seul `PRESENT` compte).
- Période : 30 jours glissants pour l'accueil, année scolaire pour les rapports. Elle est **affichée** dans les deux cas.
- C'est une règle pédagogique : la valider avec un responsable d'établissement.

### KPI-05 Moyenne générale
- **Option A (recommandée)** : moyenne **pondérée par les coefficients**, sur 20, de l'**année scolaire courante**, calculée par élève puis moyennée. C'est la même règle que celle des bulletins, à vérifier dans le code des bulletins pour garantir **une seule implémentation**.
- Option B : comportement actuel (moyenne brute de toutes les notes).
- Exclusion : notes avec `max_score <= 0`, à exclure explicitement. Aucune contrainte CHECK n'a été trouvée sur `max_score`.

### KPI-06 Revenu facturé
- **Recommandé** : somme des `total_amount` des factures émises sur la **période affichée**, par défaut l'année scolaire courante.
- Corriger le libellé ou le filtre de `dashboard-kpis` (K3). Les deux corrections changent ce qu'affiche l'écran.

### KPI-07 Effectifs
- Élèves `ACTIVE`, classes, enseignants. Les définitions actuelles sont cohérentes. Seule question : faut-il exclure les élèves sans inscription à l'année courante ?

## 3. Mise en œuvre proposée (après décision, plan + OK requis)

1. Un module unique `kpi_definitions` (fragments SQL partagés : émis, restant dû, présence, période), utilisé par `analytics`, `payments/overview` et `dashboard_home`.
2. Des tests PostgreSQL « même valeur sur tous les écrans » et « KPI = requête SQL de référence indépendante » (A3 C4).
3. Un libellé de période et de définition affiché sous chaque KPI.
4. Une note de version pour les établissements : les chiffres changent, avec les raisons.

Classement : finance + contrat d'API + plus de 3 fichiers, donc **changement important**.

## 4. Décisions requises

| # | Décision | Options |
|---|---|---|
| D-KPI-1 | Définition de l'abandon | A / B / C (§KPI-01) |
| D-KPI-2 | Impayés : encours ou échu, et libellé | A / B |
| D-KPI-3 | Source de vérité du recouvré | `payments` (recommandé) / `paid_amount` |
| D-KPI-4 | Présence : `LATE`, `EXCUSED` | A / B |
| D-KPI-5 | Moyenne : pondérée, par année | A / B |
| D-KPI-6 | Période par défaut des indicateurs | année scolaire / 30 jours / autre |

### Décisions retenues (2026-12-18, par délégation du propriétaire)

Le propriétaire a délégué ces choix (« je te laisse prendre une meilleure décision à ma place »). Ils sont prudents et réversibles, et un responsable d'établissement peut les revoir avant la publication commerciale.

| # | Décision | Raison |
|---|---|---|
| D-KPI-1 | **Option B, précisée le 2026-12-19** : abandon = inscriptions `WITHDRAWN` de l'année courante. Le dénominateur compte les inscriptions de l'année **hors `TRANSFERRED`**. Un changement de classe interne laisse l'ancienne inscription en `TRANSFERRED` et en crée une nouvelle (`crud/academic.py:917-953`, `aliases.py:163`) : sans cette exclusion, l'élève serait compté deux fois. Les changements de classe ne sont donc **pas** des abandons. Les départs vers un autre établissement restent indiscernables, d'où le libellé « Retraits (départs vers un autre établissement inclus) ». L'option A suppose un motif de retrait, absent du modèle (`models/enrollment.py:14`) ; elle sera réexaminée si ce champ est ajouté (migration, plan séparé) | Corrige le 0 structurel sans changer le schéma ; libellé honnête |
| D-KPI-2 | **Option A** : « Restant dû » = encours des factures émises, avec plancher à 0, une définition unique partagée par tous les écrans. L'« échu » vient en indicateur secondaire, libellé « dont échu » | Une seule valeur par écran ; le comptable voit les deux |
| D-KPI-3 | Recouvré = `payments` `COMPLETED`. La bascule n'a lieu **qu'après** un rapprochement en recette avec un écart nul | `paid_amount` est dénormalisé, sans contrôle |
| D-KPI-4 | **Option A** : `LATE` = présent, `EXCUSED` sort du dénominateur | Usage scolaire courant ; à confirmer par un responsable pédagogique |
| D-KPI-5 | **Option A** : moyenne pondérée de l'année courante, qui **réutilise** le calcul des bulletins (pas de seconde implémentation) | Le chiffre doit correspondre au bulletin |
| D-KPI-6 | Période par défaut : **année scolaire courante**. Exception : la présence de l'accueil reste sur 30 jours glissants. La période est affichée sous chaque KPI | Coût borné (cf. P606 L5) et lecture non ambiguë |

Ces décisions valent accord pour **écrire le plan d'implémentation**. Chaque lot reste une PR distincte, avec des tests rouges avant / verts après, et passe par la suite PostgreSQL (RLS réelle).

## 5. Limites

- Analyse statique uniquement : aucun KPI n'a été calculé, aucun rapprochement exécuté.
- La présence d'un motif de retrait (KPI-01 A) et la règle des bulletins (KPI-05 A) sont **à vérifier** dans le code avant le plan d'implémentation.
- Score de maturité inchangé.
