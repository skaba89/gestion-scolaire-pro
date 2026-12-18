# 07 — Data engineering et BI (P509, P510)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé ; analyses statiques et tests ciblés en conteneur bridé (`--network none --cpus 1 --memory 1500m`, image `gsp-rec-api:b4981d78`). — détail : annexe A3.

| Sujet | Constat | Statut |
|---|---|---|
| Montants | NUMERIC(14,2) depuis `20261214_0004` | acquis (REC) ; pas en production |
| Contraintes CHECK | aucune sur les tables historiques (montants, `paid_amount` ≤ total, notes, statuts) | à poser après contrôle I1–I9 |
| `paid_amount` | mis à jour à 5 endroits, sans rapprochement avec `SUM(payments)` | ouvert |
| Audit | paiements, factures, imports, saisies en masse tracés ; **notes, présences, élèves modifiés sans trace** | ouvert |
| Doublons | import : matricule + identité ; création manuelle : aucun contrôle | ouvert |
| Import | 5 Mo, tenant, permission ; quota `max_students` non appliqué, pas de plafond de lignes | ouvert |
| KPI abandon | **structurellement 0** : compte `DROPPED`, l'application écrit `WITHDRAWN` | **décision** : un retrait (transfert ?) est-il un abandon ? |
| KPI impayés | 3 définitions selon l'écran | **décision** |
| Trésorerie | aucun indicateur (pas de module de dépenses) | absent |
| Vérification KPI ↔ SQL | aucun test ; script de rapprochement rédigé (non exécuté) | à exécuter en recette |

`tools/business_check.py` (20 contrôles, recette) n'est pas versionné et vérifie connexions et sécurité, pas la qualité des données.
