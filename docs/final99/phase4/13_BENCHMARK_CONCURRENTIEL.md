# 13 — Benchmark concurrentiel : Gestion Scolaire Pro

- **Lot** : GSP-F99-P429
- **Date de rédaction et de consultation des sources** : 2026-12-17
- **Référence du dépôt** : `skaba89/gestion-scolaire-pro`, `origin/main` = `9f09d9b0` (16-12-2026), lu en lecture seule par `git show`.
- **Nature** : recherche documentaire. Aucun produit n'a été **testé** : aucun compte créé, aucune démo demandée, aucun logiciel installé.

---

## 1. Méthode

1. **Concurrents** : recherche web (moteur de recherche, puis page officielle de l'éditeur). Pour les noms de la liste
   sans résultat, essai direct des domaines évidents (`<nom>.com`, `<nom>.gn`) par requête HTTP le 2026-12-17.
   Les pages faites en JavaScript (edugui.com) ont été lues dans leurs fichiers JavaScript publics.
2. **Trois statuts seulement** :
   - **A** = *annoncé par l'éditeur* (site, page tarifs, fiche de la boutique d'applications de l'éditeur) ;
   - **V** = *vérifié par un tiers* (presse, institution publique, document officiel non rédigé par l'éditeur) ;
   - **—** = *non trouvé* dans les sources consultées (ce qui ne prouve pas que la fonction n'existe pas).
   - **NV** = produit **non vérifiable** (introuvable ou homonymes impossibles à départager).
   « V » veut dire qu'une source indépendante le rapporte, **pas** que la fonction a été essayée.
3. **Gestion Scolaire Pro (GSP)** : seulement ce qui est écrit dans le dépôt, avec le niveau de preuve donné par le dépôt
   lui-même (« testé en CI », « bac à sable », « non vérifié »). Aucune affirmation tirée du site commercial ni de la mémoire.
   Fichiers lus : `docs/readiness/final99/PHASE3_AUDIT.md`, `docs/readiness/INVENTAIRE-FONCTIONNEL.md`,
   `MOBILE_MONEY_STATUS.md`, `OFFLINE_FIRST_REPORT.md`, `AI_GATEWAY_REPORT.md`, `SECURITY_REPORT.md`, `README.md`,
   `backend/app/services/plan_catalog.py`, `docs/COMMERCIALISATION_GUINEE.md` (en-tête), et une recherche `git grep`
   (comptabilité / SYSCOHADA) dans `backend/app`.
4. **Limites** :
   - plusieurs sites de comparateurs (Capterra, Software Advice, G2) et l'App Store ont refusé la lecture automatique (HTTP 403
     ou blocage) ; leurs notes et nombres d'avis **ne sont pas repris** ;
   - le site d'Index Éducation (PRONOTE) ne répondait pas (délai dépassé, deux essais) ; PRONOTE est documenté par une source publique
     et des articles ;
   - les chiffres d'éditeurs (nombre de clients, d'utilisateurs) sont **déclaratifs**.

---

## 2. Identification des produits demandés

| Produit demandé | Résultat | Produit retenu | Source principale |
|---|---|---|---|
| Scolarix Guinée | **Homonymes**, un seul guinéen | `scolarixgn.com` (Conakry). Écartés : l'app « Scolarix » de l'App Store, destinée à la RDC ; `scolarix.synergie-solution.com` (403) ; `scolarix.com` = page d'hébergeur par défaut | S1, S2 |
| MySchoolGN | **NV** | `myschoolgn.com` = page par défaut d'un hébergeur ; aucune autre trace | S3 |
| Edugui | Trouvé | `edugui.com` « edugui — Conakry, Guinée » | S4 |
| ScEM | **NV** | aucun résultat pertinent (deux recherches) | S5 |
| GuiSchool | **NV / homonymes** | `guischool.com` ne répond pas correctement ; « GuiSchool BEPC » est une appli de révision, pas de gestion ; « GeSchool » (SourceForge, 2013) est un autre logiciel | S6, S7 |
| GèreEcole | **NV** | aucun résultat exact ; le plus proche est « Gest'école » (France), qui n'est pas forcément le produit visé | S8 |
| SCOLAYA | **NV** | `scolaya.com` = page « domaine créé » d'un hébergeur ; aucune trace de produit | S9 |
| PRONOTE | Trouvé | Index Éducation (France) | S10, S11 |
| Odoo Education | **Ambigu** | Odoo ne vend pas d'offre « Education » officielle trouvée ; la gestion scolaire passe par des modules tiers sur l'Odoo Apps Store (dont OpenEduCat). Évalué ici comme « socle Odoo officiel + modules tiers » | S12, S13 |
| Classter | Trouvé | Classter (page tarifs) | S14 |
| Fedena | Trouvé | Fedena (page tarifs) | S15 |
| OpenEduCat | Trouvé | OpenEduCat (page tarifs) | S16 |

Concurrents guinéens **non demandés** mais trouvés pendant la recherche (à suivre) : **Sylicor** (Conakry, article de presse S17),
**Lekkol** (`lekkol.com`, page non lisible sans navigateur), **Scolaris** (suivi des frais). Seul Sylicor a une source tierce ; il figure dans la matrice.

---

## 3. Matrice concurrentielle

Légende : **A** annoncé par l'éditeur · **V** vérifié par un tiers · **—** non trouvé · **NV** non vérifiable.
Pour GSP : **P-CI** = prouvé par tests automatisés (CI ou exécution réelle documentée) · **P-part** = code présent, preuve partielle · **P-sim** = bac à sable / émulation seulement · **Abs** = absent du dépôt.

### 3.1 Produits identifiés

| Critère | **GSP** (dépôt) | Scolarix GN | Edugui | Sylicor | PRONOTE | Odoo (+ modules tiers) | Classter | Fedena | OpenEduCat |
|---|---|---|---|---|---|---|---|---|---|
| Couverture fonctionnelle (inscriptions, notes, bulletins, absences) | **P-CI** (parcours E2E, inventaire) | A | A (notes, bulletins, présences, devoirs, bourses) | V (notes, bulletins, élèves) | V (vie scolaire, S11) | A (modules tiers) | A | A | A |
| Gestion financière (frais, factures, reçus) | **P-CI** (paiement simulé, annulation, export) | A (échéancier, reçus, relances, trésorerie) | — | V (reçus, factures, rappels) | — | A (facturation Odoo + modules frais tiers) | A (« Fees & payments », facture électronique) | A (frais en standard) | A (module frais) |
| Mobile Money | **P-sim** : CinetPay, PayTech, Wave, Orange Money codés ; 483 tests, **jamais essayé avec un opérateur réel** | A (Orange Money seulement) | — | V (paiement par QR code ; Mobile Money non cité) | — | — | A « 25+ passerelles » (Mobile Money non cité) | A (« Payment Gateway Integration », Premium ; Mobile Money non cité) | — |
| Hors ligne | **P-sim** : file d'écriture différée pour les présences (60/60 tests unitaires) ; E2E en coupure réseau du navigateur ; **pas d'appareil réel** ; pas de consultation hors ligne des données | — (« connexion faible », « économie de données ») | A (saisie des notes sans réseau, puis synchronisation) | V (« en ligne comme hors connexion ») | — (l'app mobile « n'a pas vocation à fonctionner de manière autonome », S18) | — | — | — | — |
| Mobile | **P-part** : PWA + Capacitor ; appareils réels « non vérifié » | A (pages installables, pas d'app native) | — (site web ; SMS sans smartphone annoncés) | — | A (app iOS/Android gratuite, S18) | A (app Odoo générique) | A (app parents/élèves/enseignants) | A (iOS/Android) | — (non cité sur la page tarifs) |
| IA | **P-sim** : passerelle DSIG, 37 tests simulés ; **données synthétiques seulement**, DPIA non validée | — | A (assistant IA « basé sur le vrai programme ») | — | — | — | A (alerte précoce, assistant ; d'autres fonctions planifiées) | — | A (8 outils IA) |
| Comptabilité | **P-part** : exports comptables testés ; **aucun plan comptable / SYSCOHADA** dans `backend/app` | A (SYSCOHADA) | — | V (salaires, reçus, factures) | — | A (Comptabilité incluse, socle Odoo) | A (liens comptables) | A (Tally, QuickBooks) | A (module en option) |
| RH / paie | **P-part** : employés, contrats, congés, bulletins de paie (routes) ; inventaire : « Partiel » | A (paie enseignants, personnel) | — | V (« états des salaires ») | — | A (appli RH ; paie non citée) | A (personnel, dans « Campus operations ») | A (RH en standard ; paie via Paybooks, Ultimate) | — |
| Enseignement supérieur (LMD) | **P-CI partiel** : UE/ECUE, crédits ECTS, sessions de rattrapage, gel des notes testés en HTTP réel ; **jurys, compensation, diplômes absents** | — | A (« du primaire à l'université ») ; LMD non cité | — | — (PRONOTE Campus existe, non étudié) | A (modules tiers « universités ») | A (« colleges and universities ») | — | A (offre « University ») |
| Multi-établissement | **P-CI** pour l'isolation multi-tenant (RLS 133/133 tables) ; administration centrale « Partiel » | A (offre « Groupe scolaire ») | — | — | — | A (multi-sociétés, module tiers) | A (tarif groupe) | A (page « Multi-School », sans détail) | — (« Campus Management » seulement) |
| Sécurité | **P-CI** : RLS forcée, IDOR testés en HTTP réel, MFA, limite de débit sur la connexion ; CSRF/XSS/secrets non couverts | A (double authentification, journal, sauvegardes chiffrées) | — | — | V (hébergement SecNumCloud, S11) | — | — | A (« encrypted security ») | — |
| Reporting | **P-part** : tableaux de bord « testé partiellement » ; indicateurs de risque élèves « non démontré » | A (tableaux de bord, élèves à risque) | — | — | — | A (socle Odoo) | A (« Reports & insight ») | A (export de données) | — |
| Expérience utilisateur | Non mesurée : accessibilité « audit WCAG absent » ; 5 langues (README) | Non évaluable sans essai | idem | idem | V indirect : 61 % du marché français de la vie scolaire (S11) — part de marché, pas une mesure d'ergonomie | idem | idem | idem | idem |
| Prix public | **Dans le code** : 49,99 / 99,99 / 499,99 € par mois (≤ 500 / ≤ 999 / ≥ 1 000 élèves), Entreprise sur devis (`plan_catalog.py`) ; publication publique non vérifiée ici | A : 200 000 / 500 000 / 1 000 000 GNF par mois (≤ 200 / 600 / 1 500 élèves) + SMS en sus | A « tarifé en GNF », **aucun montant** | V : 8–10 M GNF par an + ≈ 1 M GNF de maintenance (S17) | — (licence annuelle selon le nombre de professeurs, S19 ; aucune grille actuelle trouvée) | A : socle par utilisateur et par mois (affiché en CAD) ; modules tiers payants à l'unité | A : sur devis, par élève et par an | A : 999 / 1 399 / 1 699 USD par an ; Entreprise sur devis | A : modules à partir de 79 USD par an ; édition communautaire gratuite (LGPL v3) |
| Support | Non documenté dans les fichiers lus | A (téléphone, WhatsApp, e-mail, démo à Conakry ; pas de SLA) | — | — | — | A (e-mail 24/5, FR/EN/ES/NL) | A (formation au démarrage ; pas de SLA) | A (e-mail, téléphone, formation) | A (services payants ; inclus non précisé) |
| Adoption commerciale démontrée | **Aucun client de référence documenté** | A : « 1 700+ élèves », 2 écoles nommées dans l'annuaire | — | V : 1 groupe scolaire nommé à Conakry (S17) | **V : > 10 000 établissements du second degré** (Cour des comptes citée, S11) | — (pas de chiffre propre à l'éducation) | A : « 40 pays », 3 établissements cités | A : « 40 000+ » établissements | A : « 3M+ utilisateurs, 90+ pays », 9 établissements cités |

### 3.2 Produits non vérifiables

| Produit | Tous critères |
|---|---|
| MySchoolGN | **NV** — domaine parqué (S3), aucune autre source |
| ScEM | **NV** — aucune source (S5) |
| GuiSchool | **NV** — homonymes, aucun logiciel de gestion trouvé (S6, S7) |
| GèreEcole | **NV** — seul un nom voisin (« Gest'école », France) trouvé (S8) |
| SCOLAYA | **NV** — domaine réservé sans contenu (S9) |

---

## 4. Gestion Scolaire Pro : forces et faiblesses prouvées

### 4.1 Forces (avec preuve dans le dépôt)

1. **Isolation entre établissements** : RLS active et forcée sur **133/133** tables portant `tenant_id` ; essais d'accès croisé (IDOR)
   faits en HTTP réel sur factures, paiements, reçus et élèves → 404 sans fuite d'information (`SECURITY_REPORT.md` §2–3).
   Aucun concurrent étudié ne publie une preuve de ce niveau.
2. **Socle scolaire testé de bout en bout** : inscription, admissions, notes, bulletins PDF, absences, factures et encaissements
   en E2E (`INVENTAIRE-FONCTIONNEL.md`).
3. **Base LMD réelle** : UE/ECUE avec cohérence des crédits, sessions de rattrapage, gel des notes après clôture, vérifiés en HTTP réel ;
   balayage de 314 routes × 9 rôles sans erreur 5xx (même document, complément F15). Parmi les produits guinéens trouvés, aucun
   n'annonce le LMD.
4. **Mobile Money conçu sérieusement, en bac à sable** : 4 fournisseurs codés, idempotence imposée en base (index unique partiel),
   état « incertain » en cas de coupure, double notification créditée une seule fois sous PostgreSQL réel ; 483 tests
   (`MOBILE_MONEY_STATUS.md` §3).
5. **IA prudente** : la passerelle DSIG refuse de démarrer sans le drapeau « données synthétiques », échoue proprement, sans
   fournisseur externe de secours (`AI_GATEWAY_REPORT.md`).
6. **Mesures de charge publiées et honnêtes** (`PHASE3_AUDIT.md`), ce qu'aucun concurrent étudié ne fournit.

### 4.2 Faiblesses (avec preuve dans le dépôt)

1. **Aucun client de référence documenté**, alors que Scolarix GN affiche des écoles et des effectifs, Sylicor a un client cité par la presse,
   et PRONOTE est utilisé dans plus de 10 000 établissements.
2. **Mobile Money jamais essayé avec un opérateur réel** : ni bac à sable officiel des fournisseurs, ni téléphone en Guinée
   (`MOBILE_MONEY_STATUS.md` §5). Scolarix GN annonce déjà Orange Money.
3. **Hors ligne limité** : file d'écriture pour les présences seulement, testée en émulation navigateur ; aucune lecture hors ligne
   des données ; aucun essai sur appareil réel (`OFFLINE_FIRST_REPORT.md` §4–5 ; inventaire : « Appareils mobiles réels — Non vérifié »).
   Edugui (annoncé) et Sylicor (presse) mettent le hors ligne en avant.
4. **Capacité** : p95 ≈ 1 s à 50 utilisateurs simultanés (objectif non tenu, exports à 2,1 s) ; à 100, arrêt automatique (jusqu'à 10,2 %
   d'erreurs, p95 jusqu'à 30 s). Limite : processeur de l'API, avec un surcoût fixe d'environ 20 ms par requête (`PHASE3_AUDIT.md`).
5. **IA non utilisable sur des données réelles** tant que la DPIA n'est pas validée (`AI_GATEWAY_REPORT.md` §4, §7).
6. **Pas de comptabilité générale** (aucun plan comptable ni SYSCOHADA trouvé) ; Scolarix GN annonce SYSCOHADA.
7. **RH/paie, administration centrale, notifications externes, WhatsApp, indicateurs de risque** : « Partiel » ou « P0 ouvert »
   (inventaire).
8. **LMD incomplet** : jurys, compensation, capitalisation configurable, stages, mémoires et diplômes hors périmètre (inventaire).
9. **Sécurité non couverte** : CSRF/XSS au-delà du registre, secrets, limite de débit par e-mail (`SECURITY_REPORT.md` §10).
10. **Prix** : grille en euros (49,99 à 499,99 € par mois). Les concurrents guinéens affichent des prix en GNF ; Scolarix GN démarre à
    200 000 GNF par mois. Aucune conversion n'a été faite ici : le taux de change n'a pas été vérifié.

---

## 5. Backlog des écarts prioritaires

| Prio | Écart | Justification (preuve) | Critère de sortie |
|---|---|---|---|
| **P0** | Premier client pilote documenté (contrat, accord de citation) | Adoption = 0 référence ; tous les concurrents guinéens trouvés en affichent au moins une (S1, S17) | Une école nommée avec son accord, un usage réel daté |
| **P0** | Recette Mobile Money avec un opérateur réel (bac à sable officiel CinetPay / Orange, puis paiement supervisé en Guinée) | Seul `httpx.post` simulé (`MOBILE_MONEY_STATUS.md` §5.1–5.4) ; Orange Money déjà annoncé par Scolarix GN | Aller-retour réel tracé, rapprochement, alerte sur « incertain » |
| **P0** | Capacité : tenir p95 ≤ 1 s à 50 utilisateurs et sans erreur à 100 | Mesures du 15-12 (`PHASE3_AUDIT.md`) ; surcoût fixe de 20 ms par requête | Paliers 50/100 rejoués en recette, seuils respectés |
| **P1** | Hors ligne sur appareils réels et lecture hors ligne des données (au moins listes de classe, notes) | `OFFLINE_FIRST_REPORT.md` §4 ; argument mis en avant par Edugui et Sylicor | Essai en mode avion sur 2 téléphones Android d'entrée de gamme, reprise sans doublon |
| **P1** | Prix et offre en GNF, alignés sur le marché local | Grille en € ; concurrents en GNF (S1, S4, S17) | Grille publique en GNF validée par le propriétaire |
| **P1** | DPIA IA (mineurs) close avant tout usage sur données réelles | `AI_GATEWAY_REPORT.md` §4, §7 ; Edugui annonce déjà un assistant IA | DPIA signée, recette D08 exécutée |
| **P1** | Comptabilité : choix entre module SYSCOHADA et intégration d'un logiciel comptable | Absence constatée ; Scolarix GN (A), Sylicor (V), Fedena (A) couvrent la comptabilité | Décision écrite ; si module, écritures et balance testées |
| **P2** | LMD complet : jurys, compensation, diplômes | Hors périmètre (inventaire) ; atout unique face aux produits guinéens trouvés | Parcours jury → relevé → diplôme en E2E |
| **P2** | RH/paie et administration centrale qualifiées | « Partiel » (inventaire) | Décision RBAC, audit, conservation |
| **P2** | Sécurité : CSRF/XSS, secrets, limite par e-mail | `SECURITY_REPORT.md` §10 | Tests réels documentés |
| **P2** | Audit d'accessibilité et test d'ergonomie avec des utilisateurs guinéens | « audit WCAG absent » (inventaire) ; UX non mesurable dans ce benchmark | Audit WCAG AA + 5 sessions utilisateurs |
| **P2** | SMS aux parents sans smartphone | Annoncé par Edugui (A) et Scolarix GN (crédits SMS) ; envoi réel non qualifié chez GSP | Envoi réel tracé, coût par SMS connu |

---

## 6. Sources (toutes consultées le 2026-12-17)

| Id | Source | URL | Type |
|---|---|---|---|
| S1 | Scolarix — site officiel guinéen (fonctions, prix en GNF, chiffres, contacts) | https://scolarixgn.com/ | Éditeur |
| S2 | Scolarix — appli App Store (RDC, homonyme) ; `scolarix.com` (page d'hébergeur) ; `scolarix.synergie-solution.com` (403) | https://apps.apple.com/jp/app/scolarix/id1637056631 ; https://scolarix.com ; https://scolarix.synergie-solution.com/ | Résultats de recherche / essai HTTP |
| S3 | MySchoolGN — domaine parqué | https://myschoolgn.com | Essai HTTP |
| S4 | Edugui — page d'accueil et fichiers JavaScript publics (fonctions, « Conakry, Guinée », « tarifé en GNF ») | https://edugui.com | Éditeur |
| S5 | Recherche « ScEM » (aucun résultat pertinent) | moteur de recherche, requêtes « ScEM logiciel gestion scolaire Afrique » et « "ScEM" école gestion scolaire » | Recherche |
| S6 | GuiSchool — `guischool.com` (réponse HTTP invalide) ; « GuiSchool BEPC » | https://guischool.com ; https://appgoblin.info/apps/com.ascama.guischoolspecialbepc | Essai HTTP / répertoire d'applis |
| S7 | GeSchool (homonyme possible) | https://sourceforge.net/projects/geschools | Dépôt de logiciels |
| S8 | Gest'école (nom voisin de « GèreEcole ») | https://www.appvizer.fr/education/admin-scolaire/gestecole ; https://www.logiciels.pro/gestecole/ | Comparateurs |
| S9 | SCOLAYA — domaine réservé sans contenu | https://scolaya.com | Essai HTTP |
| S10 | PRONOTE — présentation générale | https://www.futura-sciences.com/tech/definitions/logiciels-pronote-27459/ ; https://www.presse-citron.net/telecharger/bureautique/agenda/pronote.html | Presse |
| S11 | Question écrite n° 18483, JO du 29-09-2026 (Cour des comptes : > 10 000 établissements, 61 % du marché ; SecNumCloud) | https://questions.assemblee-nationale.fr/q17/17-18483QE.htm | Institution publique |
| S12 | Odoo — tarifs officiels | https://www.odoo.com/pricing | Éditeur |
| S13 | Modules éducation tiers sur l'Odoo Apps Store | https://apps.odoo.com/apps/modules/19.0/openeducat_erp ; https://apps.odoo.com/apps/modules/19.0/education_school_management | Boutique d'applis (éditeurs tiers) |
| S14 | Classter — tarifs et modules | https://www.classter.com/pricing/ | Éditeur |
| S15 | Fedena — tarifs et modules | https://fedena.com/pricing-and-plans | Éditeur |
| S16 | OpenEduCat — tarifs et modules | https://openeducat.org/pricing | Éditeur |
| S17 | Le360 Afrique, 14-01-2026 : Sylicor dans une école de Conakry (fonctions, hors ligne, prix) | https://afrique.le360.ma/societe/guinee-les-petits-bouts-de-papier-remplaces-par-une-application-ladministration-scolaire-reussit-son_JGOMFYQHQZHLNBPPHGASON5FP4/ | Presse |
| S18 | PRONOTE — application mobile (Futura Sciences, déjà cité en S10) ; fiche App Store (lecture bloquée) | https://www.futura-sciences.com/tech/definitions/logiciels-pronote-27459/ ; https://apps.apple.com/fr/app/id1138223804 | Presse / boutique |
| S19 | PRONOTE — licence annuelle selon le nombre de professeurs ; plaquette d'hébergement de 2019 (ancienne) | https://www.journaldugeek.com/telecharger/bureautique/agenda/pronote.html ; https://www.index-education.com/contenu/telechargement/hebergement/Plaquette-Hebergement-PRONOTE-2019.pdf | Presse / éditeur (2019) |
| S20 | Index Education (site officiel) — **ne répondait pas** le 2026-12-17 | https://www.index-education.com/fr/ | Essai HTTP (échec) |
| S21 | Autres acteurs trouvés : Lekkol, Scolaris | https://lekkol.com/ ; https://scolaris-murex.vercel.app/ | Éditeurs (non analysés) |
| D1–D9 | Dépôt GSP, `origin/main` `9f09d9b0` : `docs/readiness/final99/PHASE3_AUDIT.md`, `docs/readiness/INVENTAIRE-FONCTIONNEL.md`, `MOBILE_MONEY_STATUS.md`, `OFFLINE_FIRST_REPORT.md`, `AI_GATEWAY_REPORT.md`, `SECURITY_REPORT.md`, `README.md`, `backend/app/services/plan_catalog.py`, `backend/app/api/v1/endpoints/operational/hr.py` | https://github.com/skaba89/gestion-scolaire-pro | Dépôt (preuve interne) |

Les fiches Capterra, Software Advice et G2 de Fedena, Classter et OpenEduCat sont apparues dans les recherches mais ont refusé la lecture
(HTTP 403) : aucune note ni aucun avis de ces sites n'est repris.
