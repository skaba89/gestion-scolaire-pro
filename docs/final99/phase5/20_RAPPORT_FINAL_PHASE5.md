# 20 — Rapport de phase 5 (point au 17-12, 20 h 30 UTC)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). — la phase continue ; ce rapport sera mis à jour.

## Score : 60/100 à 21 h 15 UTC (59 à 20 h 30 avant la fusion de #829) — voir 17. GO/NO-GO : 18.

Fusionnées le 17-12 : #825 (propriétaire), #829 et #828 (accord), CI 6/6. `main` = `1a65bb5a`.

## Fait
- Audit différentiel (01) ; 5 analyses parallèles en lecture seule (annexes A1–A5, rapport sécurité privé).
- 5 PR en brouillon, chacune avec un test qui **échoue sur `main`** et passe sur la branche (sauf #825, vérifiée par la CI) : #825 (test ignoré), #826 (journaux IA), #827 (N+1), #828 (valeurs inventées), #829 (fichiers déposés).
- Alerte de supervision : réception confirmée par le propriétaire (phase 4, 14, mis à jour ici).

## Tests
- `main` : backend PostgreSQL 5083 passés, 2 ignorés (1 corrigé par #825, 1 justifié), 1 xfail (lacune RGPD, conservé) ; frontend 1532/1532 ; E2E 70/70.
- Exécutés en phase 5 (conteneur bridé) : 24 tests IA, 17 tests parents, 115 tests stockage/admissions/isolation, 1 test vitest.

## Non fait (et pourquoi)
Campagne de charge (accord, swap pleine) ; essai F1 en recette (accord) ; implémentation RGPD (décisions) ; appareil réel (18-12) ; mentions légales (informations DSIG) ; benchmark non actualisé ; signalements UI non repris.

## Décisions demandées au propriétaire
1. Fusionner #826 et #827 ; mettre la démo et la production sur `main` (la production contient encore le défaut des fichiers déposés).
2. Autoriser un essai inoffensif du défaut des fichiers en recette, et le durcissement nginx de `/minio-proxy/`.
3. RGPD : décisions D1–D11 (annexe A1), dont l'option B.
4. Sécurité : inscription publique STUDENT/PARENT sans validation voulue ? Qui attribue les rôles institutionnels ?
5. KPI : définition de l'abandon, des impayés, source du « recouvré ».
6. Textes publics : hébergement (France ? Europe ?) et chiffrement ; retrait de l'interrupteur Stripe.
7. Campagne de charge en recette (créneau, budget CPU/mémoire).
8. Rafraîchir le lockfile pour `semver` (outillage de build).
9. Informations officielles DSIG pour les mentions légales.
10. RC4 en recette, puis fenêtre de production.
11. Périmètre : cantine/transport/internat, paie, SYSCOHADA (interne ou logiciel externe), opt-in WhatsApp.
