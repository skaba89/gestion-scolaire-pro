# V30 — Audit final indépendant (FINAL99 phase 3)

Date : 2026-12-16, vers 16 h 30 UTC. Auteur : agent Claude Code (relecture humaine **non faite** ; champ « relu par »
laissé vide volontairement).

Cet audit relit les résultats de V01 à V29 à partir des preuves vérifiables (commits, CI, documents fusionnés, journaux,
état réel des environnements). Il **n'attribue pas de score 99/100** et n'en calcule aucun : un score agrégé
masquerait les points bloquants ci-dessous.

## 1. État vérifié des environnements (lecture seule, 2026-12-16)

| Élément | Valeur constatée | Source |
|---|---|---|
| `main` | `9f09d9b0` (#818) | `git log origin/main` |
| CI de `main` sur `9f09d9b0` | **verte** (workflow CI, push) | `gh run list --commit` |
| CI de `main` sur `5d9b9798` (RC du dossier V29) | verte | idem |
| Production | `RELEASE_SHA=42cd75e9`, image du 2026-12-14 ; 7 conteneurs ; `https://academy-guineenne.org/` → 200 en 0,07 s | `docker inspect`, `curl` |
| Schéma de production | `20261213_0001` d'après l'audit du 15-12 (non relu aujourd'hui, pour ne rien toucher) | `PHASE3_AUDIT.md` |
| Recette (REC) | `d9d24f96`, schéma `20261214_0004` (montants NUMERIC appliqués le 15-12) | journaux de `gsp-rec-api-1` |
| Démonstration | interface ≡ `9f09d9b0` (image `v27scan-5882bf46`, même arbre), **API `cfe845fb`** | `docker inspect` |
| Écart production → `main` | 42 commits | `git log 42cd75e9..origin/main` |
| PR ouvertes | #792 (dette TS), #799 (intégrité des données), #816 (V28), #817 (V29, brouillon) | `gh pr list` |

## 2. Légende des statuts

Un chantier reçoit le statut **le plus avancé réellement prouvé**, puis des réserves.

| Statut | Signifie |
|---|---|
| Implémenté | code écrit, sans preuve d'exécution |
| Testé localement | tests exécutés sur le poste ou le serveur de travail |
| Validé en CI | 6/6 contrôles verts sur la PR |
| Fusionné | dans `main`, CI de `main` verte |
| Qualifié en recette | rejoué sur la REC avec résultat consigné |
| Déployé | en production |
| Qualifié en production | vérifié en production après déploiement |
| Partiel | une partie seulement de l'objectif est prouvée |
| Bloqué | dépend d'une décision, d'un accès ou d'un tiers |
| Non testé | aucune preuve d'exécution |

**Aucun chantier de la phase 3 n'est « Déployé » ni « Qualifié en production »** : la production est restée en
`42cd75e9`, conformément à l'interdiction de déployer sans autorisation.

## 3. Revue par chantier

| # | Chantier | Statut prouvé | Preuve | Réserves |
|---|---|---|---|---|
| V01 | Reprise de la phase 2 | Fusionné | `PHASE3_AUDIT.md` ; PR de phase 2 #785–#801 : fusionnées sauf #792 et #799 (ouvertes), #798 et #801 (fermées) | — |
| V02 | Stabilisation GitHub / CI | Fusionné | CI de `main` verte sur `9f09d9b0` ; cause du test E2E 08 corrigée (#802) sans augmenter de délai | #801 (hausse de délai) fermée, non retenue |
| V03 | Validation du pack OVH | Fusionné, **testé à vide** | #803 : garde-fous corrigés (codes de sortie, pas de copie en base de prod, confirmation avant restauration) | aucune exécution réelle sur OVH |
| V04 | Qualification infra OVH | **Partiel** | inventaire en lecture seule (`PHASE3_AUDIT.md`) | scripts 01–15 non exécutés ; mise en route d'un serveur neuf jamais chronométrée |
| V05 | Sécurisation de la recette | Qualifié en recette | `MIGRATION_VALIDATION.md` : droits par défaut posés, rôle applicatif NOBYPASSRLS, contrôle PASS | — |
| V06 | Migration financière NUMERIC | **Qualifié en recette** | répétition réelle le 15-12 : 25,5 s d'interruption, descente disponible ; runbook `migration-montants-exacts.md` | non appliquée en production ; non rétrocompatible (interruption obligatoire) |
| V07 | PostgreSQL / RLS | Qualifié en recette | #759 ; #790 : IDOR inter-établissements refusés par HTTP réel ; 136/136 tables restaurées sous RLS forcée | relecture humaine attendue (`WAVE-2026-12-14-RLS-EVIDENCE.md`) |
| V08 | Optimisation SQL | Qualifié en recette | #759, #771 ; profilage : la lenteur vient du processeur de l'API, pas du SQL | — |
| V09 | Performance HTTP réelle | Qualifié en recette, **résultat négatif** | #804, #794 : p95 ≈ 1 s à 50 utilisateurs ; **1,8 à 30 s et jusqu'à 10,2 % d'erreurs à 100** | objectif non atteint au-delà de 50 utilisateurs simultanés |
| V10 | Exports | Partiel | #789 : export CSV des impayés, qualifié | génération asynchrone des gros volumes non faite |
| V11 | Dette TypeScript zéro | **Partiel / non fusionné** | `main` : 119 erreurs (base figée, aucune nouvelle) ; #792 descend à 39 | #792 attend une relecture ; objectif « zéro » non atteint |
| V12 | Compte financier famille | Fusionné, testé sur la démo | #767, #785 (reçu PDF serveur) ; scénario 11 réussi | reçu famille absent de la démo (API `cfe845fb`) ; non qualifié en recette sur `main` |
| V13 | Mobile Money | **Bloqué** | #797 : idempotence et échecs vérifiés en bac à sable, 0 appel réseau réel | aucun essai avec un opérateur réel (contrats, clés et autorisation absents) |
| V14 | WhatsApp et notifications | Testé localement | #795 : fournisseur par établissement, échec propre sans configuration, aucun destinataire réel | aucun envoi réel (interdit sans autorisation) ; relances automatiques éteintes par défaut |
| V15 | Hors connexion | Fusionné, testé sur la démo | #809, #810, #814 ; 12 saisies synchronisées, 0 doublon, reprise après session expirée | **navigateur Chromium émulé, pas une tablette ni un iPhone réels** |
| V16 | Passerelle IA DSIG | Fusionné, testé sur la démo | #786, #806, #808, #813 ; l'application fonctionne sans IA | données synthétiques seulement tant que la DPIA n'est pas validée |
| V17 | UI/UX premium | Fusionné | #783 (direction validée), #796 : aucune incohérence trouvée | — |
| V18 | Responsive, mobile, accessibilité | Partiel | #807 (débordements sur téléphone corrigés) | **aucun test sur appareil réel** ; pas d'audit d'accessibilité complet |
| V19 | Couverture scolaire | Fusionné (audit) | #791 ; scénarios V27 1–16 | — |
| V20 | Couverture universitaire LMD | Fusionné (audit) | #791 : aucun défaut bloquant sur les parcours testés | parcours LMD non joués à l'écran pendant V27 |
| V21 | Gouvernance des données | **Partiel / non fusionné** | #799 : audit d'intégrité ; lacune RGPD « élève sans compte » identifiée | #799 non fusionnée (le test doit être marqué « échec attendu ») ; lacune non corrigée |
| V22 | Cybersécurité | Qualifié en recette, partiel | #790 : RLS, IDOR, injection SQL, limitation de débit testés réellement | secrets, CSRF et XSS **non couverts** ; limitation par adresse e-mail absente |
| V23 | Sauvegardes distantes | Partiel | `BACKUP_RESTORE_REPORT.md` : restauration en recette, empreintes identiques ; archive des fichiers ajoutée | **perte maximale de 24 h** en production ; archive des fichiers non déployée ; restauration de la copie distante réelle non faite |
| V24 | Reprise après sinistre | Partiel | restauration en 48,2 s sur serveur prêt | serveur neuf et téléchargement de la copie distante non chronométrés |
| V25 | Supervision | **Non testé** dans cette phase | `deploy/vps/scripts/surveillance.py` existe | aucune preuve produite en phase 3 (alertes, tableau, astreinte) |
| V26 | Industrialisation Docker / CI | Partiel | CI à 6 contrôles obligatoires, branche à jour exigée | image Python non figée par empreinte ; dépendances en plages de versions (`requirements.txt`) |
| V27 | Qualification de la démo | Testé sur la démo | 18 scénarios : 9 réussis, 5 avec défaut, 2 partiels, 0 bloqué, 1 échec corrigé (#811) ; défauts corrigés #811–#815, #818 | rapport et captures conservés **hors dépôt** (`~/gsp-demo/captures/v27`) ; démo avec API `cfe845fb` |
| V28 | Documentation | Validé en CI, non fusionné | #816 : 17 documents | **Privacy.tsx annonce un chiffrement AES-256 qui n'existe pas** ; pas de mentions légales ; 11 approbations humaines manquantes |
| V29 | Release Candidate | Implémenté (dossier), **à requalifier** | #817 vise `5d9b9798` | #818 fusionnée depuis : la RC doit viser `9f09d9b0` ; tag non créé ; RC non rejouée en recette |

### Contrôles transverses

- **Aucun SKIP, N/A ou PENDING n'est compté comme réussi** dans le tableau : V04, V13, V25 restent non prouvés.
- **Correctifs post-dossier RC** : #818 (interface seule, page Scan) est arrivée après le dossier V29. Elle a sa CI
  verte et a été vérifiée à l'écran par le propriétaire sur la démo, mais la RC n'est **pas requalifiée** en recette.
- **Preuves hors dépôt** : les captures V27, la démo et la recette vivent sur le serveur ; elles ne sont pas
  versionnées. Un relecteur ne peut les consulter qu'avec un accès au serveur.

## 4. Verdicts GO / NO-GO par périmètre

| Périmètre | Verdict | Motif |
|---|---|---|
| **Démonstration privée du 26-12** (données fictives, accès privé) | **GO sous conditions** | 18 scénarios joués, défauts corrigés et vérifiés. Conditions : 1) mettre l'API de la démo sur `main` (reçu famille #785) et rejouer les scénarios 11 et 12 ; 2) recharger les données avant le 26-12 ; 3) ne pas montrer Mobile Money réel, envois réels ni IA sur des données réelles ; 4) le formulaire de démo ne doit pas annoncer le chiffrement AES-256. |
| **Release Candidate `9f09d9b0` en recette** | **NO-GO pour l'instant** | recette encore en `d9d24f96` ; aucun rejeu de la RC ; tag absent. Devient GO après mise à jour de la recette et rejeu des parcours (sur accord). |
| **Déploiement en production** | **NO-GO** | RC non qualifiée en recette ; migration NUMERIC avec interruption à planifier ; autorisation du propriétaire non donnée ; archive des fichiers et perte maximale de 24 h non traitées. |
| **Pilote avec un vrai établissement** | **NO-GO** | mentions légales absentes, politique de confidentialité inexacte (AES-256), DPIA non validée, approbations humaines manquantes (V28), supervision non prouvée (V25). |
| **Paiement Mobile Money réel** | **NO-GO (bloqué)** | aucun essai opérateur ; contrats et autorisation absents. |
| **Montée en charge > 50 utilisateurs simultanés / déploiement national** | **NO-GO** | p95 de 1,8 à 30 s et erreurs à 100 utilisateurs (V09) ; reprise sur serveur neuf non chronométrée. |
| **Usage hors ligne sur tablettes ou iPhone** | **Non qualifié** | seulement émulé dans Chromium. |

## 5. Ce qui manque pour lever les NO-GO (par ordre)

1. Mettre la recette sur `9f09d9b0`, rejouer les parcours et la migration (accord requis).
2. Mettre à jour #817 sur `9f09d9b0`, puis créer le tag (accord requis).
3. Corriger `Privacy.tsx` (AES-256), ajouter des mentions légales rédigées et validées par un humain.
4. Obtenir les approbations humaines listées dans `docs/v28/CONFORMITE_ET_APPROBATIONS.md`, dont la DPIA.
5. Décider de la fréquence de sauvegarde (24 h aujourd'hui) et déployer l'archive des fichiers.
6. Prouver la supervision (alerte reçue sur incident simulé en recette).
7. Relire et décider #792 et #799.
8. Tester l'usage hors ligne sur une tablette et un iPhone réels.
9. Réduire le coût processeur par requête avant toute montée en charge.

## 6. Limites de cet audit

- L'auteur de l'audit est aussi l'auteur d'une partie des correctifs : l'indépendance est **procédurale**
  (relecture des preuves), pas organisationnelle. Une relecture humaine reste nécessaire.
- Le schéma de production n'a pas été relu aujourd'hui (valeur du 15-12).
- Aucune signature, certification ni attestation n'est produite ou supposée par ce document.

| Champ | Valeur |
|---|---|
| Relu par | _(à compléter par un humain)_ |
| Date de relecture | _(à compléter)_ |
| Décision du propriétaire | _(à compléter)_ |
