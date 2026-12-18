# 02 — Points rouges, orange et gris (phase 6, actualisés)

- **Date** : 2026-12-18, vers 17 h UTC. **SHA** : `main` `48a226a0`. **Environnement** : poste local, lecture seule GitHub/GHCR ; VPS non accessible d'ici.
- Code couleur : **VERT** qualifié par preuve ; **ORANGE** partiel ou insuffisamment testé ; **ROUGE** bloquant, absent ou en erreur ; **GRIS** non vérifiable.
- Un point ne change de couleur qu'avec une preuve citée.

## Rouges

| # | Point | Preuve actuelle | Cause | Chantier | Débloqué par | Statut |
|---:|---|---|---|---|---|---|
| R3 | Pas de mentions légales | aucune page | informations officielles DSIG absentes | P604 | propriétaire (raison sociale, RCCM, NIF, siège, responsable de publication, hébergeur) | **bloqué** |
| R5 | Swap du VPS pleine, disque 74 % | mesure du 17-12 ; **non remesuré** (pas d'accès) | hôte mutualisé (6 produits) | P605/P610 | accès lecture seule + plan de capacité | **gris** depuis ce poste |
| R6 | p95 1,8 à 30 s à 100 utilisateurs | campagne du 15-12 ; aucune mesure depuis #827 | requêtes, pool PostgreSQL, CPU API | P606 | environnement isolé + accord de charge | ouvert |
| R7 | Mobile Money jamais essayé en réel ; pas de remboursement | annexe A4 phase 5 | contrats fournisseurs | P611 | contrats + accord | **bloqué** |
| R10 | Élève sans compte : anonymisation et export incomplets | `test_rgpd_student_without_account_gap.py:202`, `xfail(strict=True)` conservé | décisions D1–D11 non prises | P603 | décisions du propriétaire (option B) | **bloqué** |
| R13 | Trois défauts de sécurité P1 (second facteur, inscription publique, rôles institutionnels) | rapport privé phase 5 | conception | P602 | plans à valider (changements auth/RBAC) | ouvert |
| R14 | Production en `42cd75e9` au 17-12, sans #829 | constat du 17-12 ; **non remesuré** | mise à jour non autorisée | P605 | accord + fenêtre de maintenance | **gris** / bloqué |
| R15 | **Nouveau en phase 6.** Page d'accueil publique : « Hébergé en France » (`src/pages/public/SchoolFlowHomePage.tsx:476`, `:765`) | `grep` sur `main` | promesse non démontrée (localisation OVH non confirmée) | P604 | propriétaire : localisation exacte du VPS | ouvert |
| R16 | **Nouveau en phase 6.** Une image peut être publiée puis déployée pour un commit dont la CI a échoué | `publish-images.yml:13-16` (déclenché à chaque push, sans condition sur la CI) ; `deploy.sh` ne vérifie pas les contrôles | conception de #835 | P601 | plan à valider (changement CI/déploiement) | ouvert |

## Orange

| Point | Preuve | Chantier |
|---|---|---|
| Interrupteur « carte bancaire via Stripe » dans les réglages (`src/components/settings/FinanceSettings.tsx:620-634`) et « Paiement(s) Stripe » dans la documentation intégrée (`src/data/documentation/admin.tsx:204`, `parent.tsx:32`) | `grep` sur `main` ; contraire à la règle « ne pas réintroduire Stripe » | P604 |
| `docs/STATUT_ACTUEL.md:30-31` : Mobile Money et SMS « ✅ En production » | `grep` ; contredit par R7 | P604 |
| Images GHCR **publiques** ; pas de SBOM ni d'attestation de provenance à la publication ; image frontend sans utilisateur non privilégié | inspection des manifestes (voir 06) | P601 |
| `#835` jamais exercé en production : téléchargement par le VPS, refus d'une image absente avant migration, rollback | aucun déploiement depuis | P601/P605 |
| 22 journaux avec e-mail (auth, worker) | phase 5, #826 n'a traité que l'assistant IA | P602 |
| KPI : abandon à 0 (`DROPPED` jamais écrit, `WITHDRAWN` écrit), 3 définitions des impayés, recouvré de 2 sources | annexe A3 phase 5 | P609 (définitions à décider) |
| Notes, présences, fiches élèves modifiées sans historique | annexe A3 | P609 |
| Exports CSV et PDF synchrones | annexe A2 | P606 |
| Dépendances Python non figées ; 2 alertes `semver` | annexe A3 | P602 |
| Hors ligne : aucun appareil réel testé | test Android annoncé le 18-12, résultat non communiqué | P608 |
| IA : passerelle DSIG en fournisseur exclusif (#711) ; aucune évaluation versionnée, pas de DPIA | phase 5 annexe A5 | P607 |

## Gris (non vérifiables depuis ce poste)

SHA réellement démarrés en REC, DEMO et PROD ; révision Alembic déployée ; CPU, RAM, swap, disque ; état Caddy et certificats ; conteneurs du DSIG AI Gateway (Ollama, modèles) ; sauvegardes B2 du jour ; démo encore sur `073dd240` ?

## Verts acquis (rappel, preuve existante)

CI 6/6 verte sur `48a226a` ; 70/70 E2E ; restauration PostgreSQL B2 (RTO technique 19 s, RPO 17 h, 17-12) ; alerte reçue par le propriétaire ; #829 (type de fichier déposé) et #828 (chiffres inventés) sur `main`.
