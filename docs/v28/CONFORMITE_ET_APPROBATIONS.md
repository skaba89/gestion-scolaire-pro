# V28 — Vérification des mentions légales, de la confidentialité et des approbations manquantes

Réalisée le 2026-12-16 sur `main`, par lecture du code et des pages publiques.

**Ce document n'est pas une validation juridique.** Il relève des écarts entre ce que les textes publiés affirment et ce que fait le code. Il liste aussi ce qu'une personne habilitée doit fournir ou approuver. Aucune signature, certification ni attestation n'est produite ici.

## 1. Pages existantes

| Page | Fichier | Date affichée | Constat |
|---|---|---|---|
| Politique de confidentialité | `src/pages/public/Privacy.tsx` | « 17 décembre 2026 » (était « 5 mars 2026 ») | Texte en dur, en français seulement, sans référence au droit guinéen. Les affirmations inexactes relevées en section 2 ont été retirées en V28 (lot P403) ; la validation juridique du texte reste à faire. |
| Conditions générales d'utilisation | `src/pages/public/Terms.tsx` | — | Pas d'identification de l'éditeur, pas de droit applicable, pas de tribunal compétent, pas de contact. |
| Mentions légales | **absente** | — | Ni éditeur, ni immatriculation, ni directeur de publication, ni hébergeur, ni contact. |
| Consentement aux cookies | `src/components/privacy/CookieConsentBanner.tsx`, `ConsentManager.tsx` | — | Existe ; le retrait du consentement est testé (`ConsentManager.withdrawal.test.tsx`). |

## 2. Écarts entre la politique de confidentialité et le code

La colonne « Suite V28 » indique ce qui a été changé dans `Privacy.tsx` par le lot P403 (2026-12-17). Le test `src/pages/public/__tests__/Privacy.truthful.test.tsx` empêche le retour des mentions AES, santé, IBAN et « serveurs conformes au RGPD ».

| Affirmation publiée | Constat dans le code (`main`, 2026-12-16) | Gravité | Suite V28 |
|---|---|---|---|
| « Les données sensibles (santé, IBAN) sont chiffrées en AES-256 » | **Faux.** Le backend ne contient aucun chiffrement applicatif : pas d'AES, de Fernet ni de pgcrypto. `employee.bank_iban` est une colonne texte en clair. `mfa.py` le reconnaît : « there is no KMS/Fernet-style utility in this codebase yet ». Seules les **sauvegardes** sont chiffrées (B2, `deploy/vps/README.md`). | **Haute :** engagement public non tenu | Retirée. Remplacée par : chiffrement en transit HTTPS/TLS, sauvegardes hors site chiffrées (rclone `crypt`, `sauvegarde-distante.sh`), absence de chiffrement applicatif en base dite explicitement, cloisonnement RLS par établissement. |
| « Santé (si activé) : allergies, contre-indications… chiffrées » | Aucun modèle de données santé ou allergies n'a été trouvé dans `backend/app/models`. | Haute : catégorie de données annoncée mais inexistante | Retirée. |
| « Serveurs conformes au RGPD » | La production tourne sur un VPS OVH unique. Le pays du centre de données et le contrat de sous-traitance ne sont pas documentés dans le dépôt. | Moyenne : à documenter | Retirée. Pays du centre de données et contrat à fournir (section 4, n° 2) avant toute mention d'hébergement. |
| « Chaque accès ou modification est tracé (IP, utilisateur, horodatage) » | Un journal d'audit existe (module `audit`), mais il n'a pas été vérifié que **chaque lecture** est tracée. | À vérifier | Requalifiée : « les opérations sensibles sont enregistrées (utilisateur, horodatage et, lorsqu'elle est connue, adresse IP) » (`backend/app/utils/audit.py`). |
| « Obtenir une copie de vos données (disponible dans vos paramètres) » | La route `export_user_data` existe (`core/rgpd.py`). | Conforme sur le principe | Inchangée. |
| Droits « conformément au RGPD » | Aucune mention de la loi guinéenne sur la protection des données personnelles ni d'une autorité guinéenne. | À trancher par un juriste | Inchangée : relève d'un juriste. |
| « Contacter le DPO de votre établissement » | Le DPO ou la personne de contact de l'**éditeur** n'est pas nommé. | Moyenne | Inchangée : contact de l'éditeur à fournir. |

**Décision appliquée (P403) :** les affirmations fausses ont été retirées plutôt que de développer le chiffrement annoncé. Un chiffrement applicatif des champs sensibles (par exemple `employee.bank_iban`) reste un chantier sécurité à planifier séparément. La rédaction finale et la validation juridique reviennent à une personne habilitée.

## 3. Autres constats liés à la conformité

- **IA et données de mineurs :** en mode `dsig_only`, le serveur refuse de démarrer sans `DSIG_AI_SYNTHETIC_DATA=1` tant que l'analyse d'impact (DPIA) n'est pas validée (`backend/app/core/config.py`). L'IA ne doit donc pas être vendue comme utilisable sur des données réelles d'élèves avant cette validation. **Attention :** cette garde ne vaut qu'en mode `dsig_only` ; le mode par défaut du code est `external`, sans cette garde (voir section 4, n° 13).
- **Contact dans la documentation API :** OpenAPI renvoie vers `https://schoolflowpro.com/support`, un ancien domaine (`API_REFERENCE.md`).
- **Notifications :** les relances automatiques sont désactivées par défaut. Les canaux WhatsApp, push, SMS et e-mail dépendent de comptes tiers à contractualiser.
- **Paiements Mobile Money :** le code des passerelles CinetPay, PayTech, Wave et Orange Money existe, mais **aucun appel réel à un opérateur** n'a été fait. Les contrats opérateurs et les essais en bac à sable sont à obtenir.

## 4. Informations et approbations humaines manquantes

| # | Élément | Qui | Bloque |
|---:|---|---|---|
| 1 | Identité de l'éditeur pour la page de mentions légales (non créée volontairement, pour ne rien inventer) : raison sociale, forme juridique, capital éventuel, numéro RCCM, NIF, adresse du siège, directeur de la publication, téléphone et e-mail de contact ; identité et adresse de l'hébergeur | Direction DSIG | Mentions légales, CGU, documents commerciaux |
| 2 | Hébergeur : OVH, pays du centre de données, contrat de sous-traitance | Direction DSIG / exploitation | Politique de confidentialité |
| 3 | Droit applicable, tribunal compétent, loi guinéenne de référence, éventuelle déclaration auprès de l'autorité compétente | Juriste | CGU, confidentialité |
| 4 | Correction de la politique de confidentialité (section 2) | Juriste et responsable technique | Diffusion commerciale |
| 5 | DPIA « données de mineurs », dont l'usage de l'IA | Responsable de traitement / DPO | IA sur données réelles |
| 6 | Durées de conservation par catégorie (notes, présences, paiements, journaux) | Direction et juriste | Politique de confidentialité, purge |
| 7 | Modèle de contrat client et d'accord de sous-traitance avec l'établissement | Juriste | Vente |
| 8 | Grille tarifaire publique : prix en euros payables en GNF, taux, TVA éventuelle | Direction commerciale | Catalogue, fiche commerciale |
| 9 | Contrats opérateurs Mobile Money et SMS/WhatsApp | Direction | Paiements et relances réels |
| 10 | Relecture humaine des preuves RLS, sauvegarde et restauration (déjà demandée dans `docs/readiness/final99/README.md`) | Responsable sécurité | GO pilote |
| 11 | Adresse de support réelle (e-mail, téléphone) | Direction | Tous les guides |
| 12 | Validation juridique de la politique de confidentialité corrigée en V28 (nouvelle date affichée : 17 décembre 2026) | Juriste | Diffusion commerciale |
| 13 | Choix du mode IA en production (`AI_PROVIDER_MODE` : `dsig_only` ou `external`, défaut du code `external`) et mention des sous-traitants IA éventuels | Direction et responsable technique | Confidentialité, présentation institutionnelle |
| 14 | Rapport de charge de référence à joindre aux documents commerciaux (dernières mesures de recette : p95 ≈ 1 s à 50 utilisateurs simultanés, dégradation à 100) | Responsable technique | Toute affirmation de capacité |
| 15 | Essais sur téléphones et tablettes réels (appel hors ligne, PWA) | Équipe produit | Argument « hors ligne » sur appareils |
| 16 | Références clients ou témoignages, avec accord écrit des intéressés, s'il y en a un jour | Direction commerciale | Toute citation de client |

## 5. Ce qui n'a pas été fait

- Seule la politique de confidentialité a été modifiée (retrait des affirmations fausses, lot P403). Les CGU n'ont pas été modifiées.
- Aucune page de mentions légales n'a été créée : son contenu (n° 1) doit venir d'une personne habilitée.
- Aucun avis juridique n'a été demandé ni simulé.
- Les textes des CGU et de la confidentialité n'ont pas été comparés à la loi guinéenne : cela relève d'un juriste.
