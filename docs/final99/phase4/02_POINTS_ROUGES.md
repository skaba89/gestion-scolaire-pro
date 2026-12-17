# 02 — Points rouges, phase 4

- **Date** : 2026-12-17. **SHA** : `main` `9f09d9b0` au départ ; mis à jour le 2026-12-17 à 13 h UTC sur `main` `721e625c` (code = RC2 `6c5c5386`).
- Un point quitte cette liste seulement avec une preuve (commit, CI, mesure). Statut « bloqué » = attend un accès,
  une décision ou un tiers.

| # | Point rouge | Preuve | Risque | Action | Critère de sortie | Statut |
|---:|---|---|---|---|---|---|
| R1 | Security Scan rouge sur toutes les PR (Vite GHSA-p4f5-76q4-ffq7, critique) | journaux CI du 17-12 | élevé | #820 | Security Scan vert sur #820 puis sur chaque PR mise à jour | **levé** : #820 fusionnée (`c80a546d`), Security Scan vert ensuite sur #792, #816, #822, #799 |
| R2 | `Privacy.tsx` annonce un chiffrement AES-256 inexistant | code : aucun chiffrement applicatif, `bank_iban` en clair | élevé (promesse trompeuse) | P403 | texte exact + test | **levé** : #816 fusionnée (`2cfdcc90`), test `Privacy.truthful.test.tsx` |
| R3 | Pas de mentions légales ; éditeur non identifié dans les CGU | absence de page | élevé (juridique) | P403 liste les informations | page validée par un humain | **bloqué** (informations éditeur) |
| R4 | Recette en `d9d24f96`, RC non rejouée | `docker inspect gsp-rec-api-1` | élevé | P408 | REC = SHA RC, parcours rejoués | **levé** : REC en `6c5c5386` le 17-12 (accord), 20/20 contrôles métier, 70/70 parcours — voir 06 |
| R5 | Disque du VPS à 91 %, swap pleine | `df`, `free` | élevé (tous les produits) | nettoyage ciblé | < 80 % | **bloqué** (accord) |
| R6 | Performance : p95 1,8–30 s et erreurs à 100 utilisateurs | campagne du 15-12 (#804) | élevé au-delà de 50 utilisateurs | P410/P411 | p95 < 500 ms au palier cible | ouvert |
| R7 | Mobile Money jamais essayé avec un opérateur réel | `MOBILE_MONEY_STATUS.md` | élevé (commercial) | P413 | transaction autorisée réconciliée | **bloqué** (contrats, accord) |
| R8 | Restauration de la copie distante B2 jamais faite ; perte max 24 h | `BACKUP_RESTORE_REPORT.md` | élevé | P426 | restauration isolée chronométrée ; RPO décidé | **bloqué** (accord) |
| R9 | Supervision non prouvée (aucune alerte reçue) | aucune trace | élevé | P427 | alerte reçue sur incident simulé | ouvert |
| R10 | Lacune RGPD « élève sans compte » | #799 | élevé (mineurs) | P404 | anonymisation testée | en cours |

## Points orange principaux

Dette TypeScript (119 sur `main`), hors ligne non testé sur appareil réel, IA limitée aux données synthétiques (DPIA),
XSS/CSRF/secrets non couverts par l'audit #790, archive des fichiers non déployée, image Python non figée par empreinte.
