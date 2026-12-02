# Site public et sites vitrines — audit, architecture et maturité

> État établi le **2026-11-25** à partir du code de `main` (après #600) et de vérifications en
> lecture seule sur la production ; section 4 bis et maturité revues le **2026-11-30** (lecture du code
> de `main` après #618, sans accès à la production). Le code fait foi : mettre ce document à jour à chaque lot.
> Architecture détaillée des modèles premium : [`src/public-site/README.md`](../../src/public-site/README.md).

## 1. Architecture actuelle (trois couches, toutes en service)

| Couche | Où | Rôle |
|---|---|---|
| Accueil « historique » | `src/pages/public/TenantLanding.tsx` + `src/pages/public/landing/*` (4 modèles) | Page d'accueil d'un établissement selon son type (`src/lib/tenantTemplateGroup.ts`). |
| Pages libres (CMS) | `PublicPage` (backend `core/public_pages.py`), `src/pages/admin/PublicPagesManager.tsx`, `SectionsBuilder.tsx`, `PublicPageView.tsx` | Pages composées de sections JSON, publiées ou non, ordonnées ; formulaires de contact. |
| Modèles premium | `src/public-site/` (registre, 15 sections partagées, jetons de thème) | 3 modèles (School Excellence, Campus Prestige, Primary Bloom) choisis par `settings.landing.site_template_id`, rendus avant l'accueil historique. |

Données publiques : `GET /tenants/public/` (annuaire), `GET /tenants/public/{slug}/` et
`/tenants/slug/{slug}/` (profil), `/tenants/public/{slug}/pages|nav/`, `POST
/tenants/public/{slug}/submit-form/`, `/admissions/public/*`. Réglages du site : `settings.landing`
(`TenantLandingSettings`, `backend/app/schemas/tenants.py`), édités dans `LandingPageEditor.tsx`.

## 2. Inventaire des pages publiques

| Page | Route | Statut | Remarques |
|---|---|---|---|
| Accueil plateforme | `/` | Fonctionnelle | `SchoolFlowHomePage`. |
| Annuaire des établissements | `/annuaire` | Fonctionnelle | Données réelles uniquement ; filtres région et préfecture côté serveur (`GET /tenants/public/?q&type&region&prefecture&city`, listes via `GET /tenants/public/facets/`) ; recherche par nom et type ; pas encore de filtre par cycle, statut public/privé ni diplôme. |
| Formations et implantations | `/ecole/:slug/offre` | Fonctionnelle | Cycles et niveaux, filières, facultés et départements, campus si l'établissement les publie (`show_campuses`, désactivé par défaut). Aucun responsable publié. Accessible depuis l'annuaire et le menu des 7 modèles d'accueil. |
| Site d'un établissement | `/ecole/:slug`, `/:slug` | Fonctionnelle en dev | Cassée en production jusqu'au déploiement de #600 (PUBLIC-DOMAIN-01). |
| Pages libres | via `PublicPageView` | Fonctionnelle | Publié / non publié ; pas de brouillon versionné ni de relecture. |
| Admissions, statut, réinscription | `/admissions/:slug`, `/info/:slug`, `/inscription/:slug…` | Fonctionnelles | Réutilisent le module d'admissions. Traduites en 5 langues avec sélecteur de langue (2026-11-25, sous-lot T1). |
| Programmes, calendrier, contact | `/programmes|calendrier|contact/:slug` | Fonctionnelles | Programmes = niveaux. |
| Confidentialité, conditions | `/privacy`, `/terms` | Fonctionnelles | Textes non traduits. |
| Tarifs, inscription d'une école | `/tarifs`, `/inscription` | Fonctionnelles | |
| Annuaire national des formations (tous établissements) | — | **Absent** | Catalogue public transversal à créer (tables isolées par établissement : migration). |
| Annuaire des enseignants | — | **Absent** | Profils publics à consentement explicite à concevoir. |
| Actualités, événements (contenus éditoriaux) | — | **Absents** | Seules des « annonces » existent dans `settings.landing`. |
| Sitemap XML, canoniques, données structurées, hreflang | — | **Absents** | `public/robots.txt` existe. |

## 3. Matrice des modules publics par type d'établissement (état réel)

| Type | Ce qui existe | Manque |
|---|---|---|
| Maternelle / primaire | Modèle Primary Bloom, accueil « primaire », admissions | Pédagogie, activités, vie scolaire dédiées |
| Collège / lycée | Accueil « lycée », School Excellence, programmes (niveaux) | Séries, spécialités, orientation |
| Université / supérieur | Accueil « université », Campus Prestige, départements publiés avec leurs matières | Facultés, licences/masters/doctorats, recherche |
| Centre / formation professionnelle | Accueil par défaut | Sessions, certifications, tarifs |
| Multi-cycles | — | Navigation par cycle |

## 4. Sécurité et confidentialité (constats et corrections)

| Identifiant | Constat | État |
|---|---|---|
| PUBLIC-DOMAIN-01 (P1) | Tout hôte inconnu pris pour un domaine d'école : `/ecole/<slug>` introuvable en production. | Corrigé (#600), déployé le 2026-11-25 (`12d26b4`). |
| CUSTOM-DOMAIN-CLAIM-01 (P2) | Domaine personnalisé lu dans un champ libre, ni vérifié ni unique : une école pouvait revendiquer le domaine d'une autre. | Corrigé (option B) : résolution par domaine désactivée (404) jusqu'au lot « domaines personnalisés ». |
| PUBLIC-STATS-01 (P3) | Nombres d'élèves et d'enseignants publiés par l'API même quand l'école les masque. | Corrigé : 0 quand `show_stats` est faux. |
| — | Trois erreurs du profil public ignorées sans trace. | Corrigé : journalisées (identifiant d'établissement seulement). |
| — | `page_size` de l'annuaire sans plafond. | Corrigé : 200 au plus. |
| Acquis | Formulaires publics : pot de miel, limite de débit par IP et établissement, RGPD ; e-mail/téléphone du compte administrateur jamais publiés ; liens sociaux filtrés contre `javascript:`. | Tests existants. |

### 4 bis. Constats du 2026-11-30

| Identifiant | Constat | État |
|---|---|---|
| PAGES-WIPE-01 (P0) | L'éditeur se remplissait depuis la liste, qui ne contient ni sections, ni SEO, ni couleurs : enregistrer une page effaçait son contenu ; la dupliquer créait une copie vide ; changer le titre changeait l'adresse publiée. | Corrigé (`PublicPagesManager.content.test.tsx`), déployé le 2026-12-02 (`874e0575`). Pages déjà vidées en production : non vérifié, aucun historique pour les restaurer. |
| PAGES-RLS-01 (P1) | Sous le rôle restreint : listes et menu des pages vides, page publiée introuvable, message envoyé depuis une page refusé (404). Prouvé par 4 tests PostgreSQL rouges ; aucune donnée exposée. | Corrigé (`test_public_routes_rls_restricted_role.py`), déployé le 2026-12-02 (`874e0575`). Production non vérifiée. |
| PAGES-LOCK-01 (P1) | Introduit par CMS-1a (#623) : attendre le verrou d'une page figeait un processus de l'API. Prouvé par 3 tests PostgreSQL rouges. | Corrigé (`test_public_pages_lock.py`), déployé le 2026-12-02 (`874e0575`), avec #623. |
| PAGES-PUBLISH-01 (P2) | STAFF peut créer une page déjà publiée par l'API, alors que modifier et publier exigent administration ou direction. | Corrigé (D1 : `test_public_page_drafts.py`), déployé le 2026-12-02 (`874e0575`). |
| SETTINGS-REPLACE-01 (P2) | Hors site public : `PATCH /tenants/{id}/` remplace tous les réglages, y compris les règles académiques et LMD, que `PATCH /tenants/settings/` refuse pourtant de modifier (lecture du code). | Corrigé (`test_protected_settings.py`), déployé le 2026-12-02 (`874e0575`). |
| SETTINGS-BILLING-01 (P1) | Hors site public : par les deux routes de réglages, un compte `settings:write` modifiait ses quotas et sa date de fin d'abonnement, même à l'avance. Prouvé par des tests rouges. | Corrigé (`test_protected_settings.py`), déployé le 2026-12-02 (`874e0575`). Valeurs déjà modifiées en production : non vérifié. Sans verrou, un enregistrement simultané à un paiement peut réécrire l'ancien quota. |
| SEO-TITLES-01 (P2) | Titre des pages d'école remplacé par l'identifiant technique pour un compte connecté, titre générique sur quinze pages publiques, description et Open Graph en double (celle de la plateforme en premier). Espaces connectés indexables. | Corrigé (`TenantHead.titles.test.tsx`), déployé le 2026-12-02 (`874e0575`). Limite : sans JavaScript, la page servie garde les valeurs de la plateforme. |
| CSV-EXPORTS-01 (P2) | Hors site public : exports CSV (élèves, utilisateurs, factures, audit, département, paiements, rapport officiel) sans neutralisation des formules, ou au seul début de cellule. | Corrigé (`test_csv_exports_formulas.py`, `csvExports.test.ts`), déployé le 2026-12-02 (`874e0575`). |
| RGPD-ACCESS-01 (P2) | Hors site public : l'administration d'établissement n'a pas `rgpd:read`, que la direction possède. | Ouvert — accord obtenu, lot à venir. |
| STAFF-CYCLES-LOCK-01 (P2) | Hors site public : `PUT /education/staff-cycles/{user_id}/`, seule autre route `async` repérée qui attend un verrou dans la boucle (analyse du code ; les trois imports prennent leur verrou hors de la boucle, sans attente). Prouvé par un test PostgreSQL rouge. | Corrigé (`test_staff_cycles_lock.py`), déployé le 2026-12-02 (`874e0575`). |
| PAGES-LINK-01 (P2, relevé de P3) | Liens des sections, site web et réseaux sociaux (Primary School) sans filtre d'affichage ; l'accueil d'école **suivait d'office** le site saisi. La CSP limite l'exécution de `javascript:`. | Corrigé (`PublicLinks.security.test.tsx`), déployé le 2026-12-02 (`874e0575`). |
| PAGES-CSV-01 (P2) | Export CSV des messages : un visiteur peut y placer une formule exécutée par le tableur. | Corrigé (`test_public_form_csv_injection.py`), déployé le 2026-12-02 (`874e0575`). Reste : autres exports CSV à auditer. |
| PAGES-PREVIEW-01 (P2) | « Prévisualiser » un brouillon ouvre une page introuvable. | Corrigé (aperçu privé, `PublicPagesManager.history.test.tsx`), déployé le 2026-12-02 (`874e0575`). |
| PAGES-TEMPLATE-01 (P2) | Le choix « Moderne / Classique / Minimal » d'une page n'a aucun effet à l'affichage. | Ouvert — à brancher ou retirer. |
| SEO-CANONICAL-01 (P1) | `index.html` déclare l'accueil de la plateforme comme adresse canonique de **toutes** les pages : les sites d'établissement risquent de ne pas être indexés. | Corrigé (`TenantHead.seo.test.tsx`), déployé le 2026-12-02 (`874e0575`). Reste : `/ecole/x` et `/x` ont chacune leur adresse canonique ; rien sans JavaScript. |
| A11Y-ZOOM-01 (P2) | `user-scalable=no` empêche d'agrandir la page. | Corrigé (`TenantHead.seo.test.tsx`), déployé le 2026-12-02 (`874e0575`). |
| E2E-PAGES-01 (P2) | `public-pages-journey.spec.ts` n'est lancé par aucune configuration de CI, et appelle une route PATCH qui n'existe pas. | Ouvert. |

**Domaines personnalisés — à faire (lot dédié).** `tenant_domains` (unicité, jeton DNS,
vérification par la plateforme) est sous RLS forcée : la résolution publique demande une fonction
SQL `SECURITY DEFINER` (même méthode que `resolve_payment_tenant`, migration 20261007_0001), puis des
certificats TLS côté proxy et une vérification DNS automatisée.

## 5. Maturité (mesurée sur preuves, non certifiée)

| Domaine | Poids | Observé | Justification |
|---|---:|---:|---|
| Pages publiques et design premium | 15 | 8 | 3 modèles premium + 4 historiques, sections partagées ; textes non traduits ; site d'établissement cassé en production avant déploiement de #600. |
| Modularité multi-établissements | 15 | 6 | Modèle par type d'établissement ; pas de modules publics par cycle ni par abonnement. |
| Annuaires et recherche | 10 | 5 | Annuaire des établissements filtré côté serveur (région, préfecture, ville, type, nom) ; offre et implantations par établissement ; pas d'annuaire national des formations ni des enseignants. |
| CMS et constructeur de pages | 15 | 12 | Pages libres, sections, ordre, publication ; perte de contenu et routes publiques corrigées en dev (PAGES-WIPE-01, PAGES-RLS-01) ; modèles de page sans effet ; historique, restauration, brouillon et publication (CMS-1a, 1b, 1c), aperçu privé, éditeur de brouillon, archivage ; relecture (désactivée par défaut, sans notification). |
| Admissions et parcours visiteurs | 10 | 7 | Candidature, statut, réinscription, contact, protections anti-spam. |
| Sécurité et isolation multi-tenant | 15 | 11 | Isolation testée sous rôle restreint ; domaines personnalisés à construire. |
| SEO, accessibilité et performance | 10 | 3 | `robots.txt`, métadonnées partielles ; adresse canonique, zoom, titres et indexation corrigés en dev ; pas de sitemap ni de mesure Lighthouse. |
| Tests, qualité et déploiement | 10 | 6 | Tests unitaires et PostgreSQL des routes publiques ; aucun parcours E2E du constructeur de pages en CI. |
| **Total** | **100** | **≈ 58** | Objectif 99/100 non atteint. |

## 6. Feuille de route proposée (chaque lot : plan validé, PR, CI verte)

0. Intégrité du constructeur (PAGES-*), adresse canonique et zoom, parcours E2E en CI.
1. Domaines personnalisés : fonction de résolution, vérification DNS, TLS.
2. Annuaires, suite : catalogue national des formations, annuaire des enseignants (consentement), filtres par cycle et statut.
3. CMS éditorial : brouillon, prévisualisation privée, publication, historique.
4. SEO : sitemap par établissement, canoniques, Open Graph, données structurées.
5. Traduction des pages publiques (fr, en, es, ar, zh).
6. Parcours E2E du site public et mesures Lighthouse.

## 7. Traduction des pages publiques

- **T1 (parcours candidat, 2026-11-25)** : informations d'admission, formulaire de candidature,
  portail d'inscription, statut du dossier, réinscription, contact et formulaire de contact des
  modèles premium — espace de noms `publicJourney`, 5 langues, sélecteur de langue sur chaque page.
- **T2 (découverte, 2026-11-26)** : annuaire des établissements, page de connexion (administration de
  la plateforme), inscription d'une école — espaces de noms `publicDirectory`, `connectionHub`,
  `register`, 5 langues.
- **T3a (modèles premium, 2026-11-26)** : School Excellence, Campus Prestige, Primary Bloom et leurs
  sections partagées (barre de navigation, pied de page, bannière, galerie, carrousel, appel à
  l'action) — espaces de noms `siteTemplates`, `siteSections` ; le contenu saisi par l'établissement
  n'est jamais traduit.
- À faire : T3b (4 modèles d'accueil historiques), T4 (pages légales : texte français faisant foi,
  avertissement traduit — Q-T1).
- **Relecture** : les traductions anglaise, espagnole, arabe et chinoise ont été rédigées sans
  relecture par un locuteur natif ; à faire relire avant un lancement national ou international.
- **Contenus génériques** : la page d'informations d'admission affichait des délais, des pièces et
  des modes de paiement inventés et promettait des e-mails jamais envoyés (ADMISSION-EMAIL-PROMISE-01,
  corrigé le 2026-11-25 : seules les promesses réelles restent) ; la page `/contact/:slug` affiche des
  horaires fixes (8 h – 17 h) et n'envoyait pas le message (CONTACT-FAKE-SEND-01 — corrigé le
  2026-11-25, avec la réponse aux messages depuis « Messages reçus »).


## 8. Plans (validés le 2026-11-30, sauf annuaire des enseignants)

Principe commun : un lot = une PR = une validation humaine ; tests rouges avant, verts après ; aucune
migration existante modifiée ; aucun droit ajouté par défaut ; isolation testée sous le rôle restreint.

### 8.0 Préalables (bloquants)

| Identifiant | Constat (lecture du code) | Correction proposée |
|---|---|---|
| PAGES-RLS-01 | Les quatre routes publiques de `core/public_pages.py` (pages, navigation, page, formulaire) lisent des tables sous RLS **sans poser le contexte de l'établissement**, contrairement au profil public. Prouvé par 4 tests PostgreSQL rouges. Production non vérifiée. | `enter_tenant_context_or_404(db, tenant.id)` après la résolution de l'établissement actif. Aucune politique RLS modifiée. |
| CONSENT-WITHDRAW-01 (corrigé, `test_consent_withdrawal.py`, déployé le 2026-12-02 en `874e0575`) | `POST /consent/record/` : `ON CONFLICT DO NOTHING` sans contrainte d'unicité trouvée, donc chaque choix insère une ligne. Après un retrait, l'ancienne ligne « accordé » subsiste, reste comptée et est relue comme valable par `ConsentManager`. | Retrait effectif des lignes précédentes, lecture du dernier choix, sans supprimer l'historique. **Ne pas réutiliser cette table pour les enseignants avant correction.** |
| PAGES-PUBLISH-01 | STAFF peut créer une page déjà publiée. | Création par STAFF forcée en brouillon (décision D1). |

### 8.1 CMS-1 — brouillon, aperçu privé, versions, restauration

Principe : `public_pages` **reste la version en ligne**. Le travail en cours est stocké à part : les
lectures publiques ne peuvent donc pas exposer un brouillon.

**Migration additive** `public_page_versions` (après `20261125_0001`, `backward_compatible`) :
`id`, `tenant_id` (FK CASCADE), `page_id` (FK CASCADE), `number` (unique par page), `status`
(`DRAFT`, `IN_REVIEW`, `APPROVED`, `PUBLISHED`, `ARCHIVED`), `snapshot` JSON (titre, adresse, type,
sections, modèle, couleurs, SEO, navigation), `base_number`, `author_id`, `reviewer_id` (FK SET NULL),
`note`, `created_at`, `updated_at`, `published_at`. RLS ENABLE + FORCE. Un seul brouillon actif par page
(index unique partiel). Aucune donnée existante réécrite : la première modification capture d'abord la
version en ligne. La suppression d'une page emporterait son historique : proposer l'archivage (D4).

**Étapes** (une PR chacune) :

| PR | Contenu | Migration |
|---|---|---|
| CMS-1a (fusionné, #623 et #624) | Table, capture automatique de la version précédente à chaque `PUT` qui change le contenu (même transaction), liste et restauration **vers un brouillon**. Le contrat `PUT` est inchangé. Sans écran. | Oui |
| CMS-1b (fusionné, #625 et #627) | Brouillon : `GET/PUT /public-pages/{id}/draft/`, publication `POST /{id}/publish/`. Verrou optimiste : publier sur une version périmée renvoie 409. | Non |
| CMS-1c (fusionné, #626) | Écran d'historique. Aperçu privé authentifié dans l'administration, rendu par `PublicPageView`, `noindex`. Ni lien public ni jeton d'URL. | Non |
| CMS-1d | Relecture : soumettre, demander des corrections, valider, publier, archiver ; journal d'audit. | Non |

CMS-1d est livré en deux lots. **Archivage** (fusionné, #628) : colonne additive `archived_at`
(migration `20261130_0002`, non prévue au plan initial). **Relecture** : API fusionnée (#629) ; écran fusionné (#630) ; différences avant validation fusionnées (#631). Réglage
`settings.publicPages.editorialWorkflow`, hors de `settings.landing` qui est publié par le profil public. L'effacement définitif
d'une page (demande RGPD) n'a plus de route : procédure à décider.

**Droits** (aucun rôle ni permission nouveaux) :

| Action | STAFF | Administration, direction |
|---|---|---|
| Créer une page (brouillon), lire, prévisualiser | Oui (déjà) | Oui |
| Modifier le brouillon d'une page | **Non** (D2) | Oui |
| Publier, valider, restaurer, archiver | Non | Oui |

**Activation** : réglage `settings.publicPages.editorialWorkflow`, **désactivé par défaut**. La capture des
versions (CMS-1a) est, elle, toujours active : c'est le filet de sécurité qui manquait à PAGES-WIPE-01.

**Tests** : restauration à l'identique ; brouillon absent des routes publiques ; isolation A/B ;
publications concurrentes (une gagne, l'autre reçoit 409) ; STAFF refusé ; retour arrière de l'image ;
migration aller-retour ; parcours E2E.

**Retour arrière** : l'ancienne image ignore la table et continue de lire `public_pages`. Le `downgrade`
supprimerait l'historique : jamais en production sans sauvegarde.

### 8.2 ANN-1 — annuaire national des formations

Les filières, niveaux et facultés sont sous RLS, établissement par établissement. Deux options :

- **A (recommandée)** : table `public_program_entries`, catalogue **publié volontairement**, sans donnée
  personnelle : `tenant_id`, `source_type`, `source_id`, nom, niveau ou cycle, description, dates.
  RLS FORCE en écriture par établissement ; lecture publique par une fonction `SECURITY DEFINER` bornée
  (méthode de `20261007_0001`), limitée aux établissements actifs ayant donné leur accord.
- B : agrégation établissement par établissement à chaque requête. Pas de migration, mais coût
  proportionnel au nombre d'établissements sur une route anonyme : écartée.

| PR | Contenu | Migration |
|---|---|---|
| ANN-1a | Table, fonction, réglage `show_in_program_directory` (**désactivé par défaut**), alimentation à l'activation et retrait immédiat à la désactivation. | Oui |
| ANN-1b | `GET /public/programs/` : recherche, région, type, niveau ; pagination plafonnée, limite de débit. Page `/formations` en 5 langues. | Non |
| ANN-1c | Filtre par cycle dans `/annuaire` ; statut public ou privé si la donnée existe (aucune valeur inventée). | À établir |

**Tests** : établissement inactif ou non volontaire invisible ; retrait immédiat ; aucune autre colonne
accessible par la fonction ; pagination ; isolation A/B sous rôle restreint.

### 8.3 ANN-2 — annuaire des enseignants (consentement)

**Préalable : CONSENT-WITHDRAW-01 corrigé, et textes validés par une personne compétente en droit** (D5).

- Trois conditions cumulées : activation par l'établissement, **consentement personnel** de l'enseignant
  depuis son propre compte, compte actif. L'administration ne peut jamais consentir à sa place.
- Table dédiée `teacher_public_profiles` (RLS FORCE) : profil, champs choisis un à un, version du texte
  accepté, dates d'accord et de retrait. Les données publiques sont **copiées**, jamais lues dans `users`.
- Champs possibles : nom d'usage, discipline, présentation, photo publique dédiée. **Exclus** : e-mail,
  téléphone, adresse, date de naissance, données RH, horaires, classes, identifiants de compte.
- Retrait immédiat ; compte désactivé ou supprimé : profil invisible. Page `noindex` par défaut.
- Aucun mineur : seuls les comptes au rôle TEACHER, jamais un élève.

| PR | Contenu | Migration |
|---|---|---|
| ANN-2a | Table, consentement et retrait par l'enseignant, journal d'audit, effacement RGPD. | Oui |
| ANN-2b | Page publique par établissement, sans annuaire national. | Non |

### 8.4 Décisions

Recommandations D0 à D4, D6 et D7 **validées le 2026-11-30** (développement seulement : ni fusion, ni
déploiement). **D5 reste ouverte : ANN-2 (enseignants) bloqué.**

| N° | Question | Recommandation |
|---|---|---|
| D0 | Corriger PAGES-RLS-01 (contexte RLS) ? | Oui, en premier |
| D1 | STAFF crée uniquement des brouillons ? | Oui |
| D2 | STAFF peut modifier un brouillon (droit nouveau) ? | Non |
| D3 | Nombre de versions gardées par page ? | Toutes au départ ; purge à décider après mesure |
| D4 | Supprimer une page devient-il archiver ? | Oui |
| D5 | Qui valide les textes de consentement ? | Personne désignée par vous ; ANN-2 bloqué d'ici là |
| D6 | Annuaire des formations : option A ? | Oui |
| D7 | Corriger CONSENT-WITHDRAW-01 ? | Oui, lot séparé |

**Ordre** : PAGES-RLS-01 → CMS-1a → 1b → 1c → 1d → ANN-1a → 1b → 1c → CONSENT-WITHDRAW-01 → ANN-2a → 2b.
