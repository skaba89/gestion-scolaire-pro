# V28 — Vérification des mentions légales, de la confidentialité et des approbations manquantes

Réalisée le 2026-12-16 sur `main`, par lecture du code et des pages publiques.

**Ce document n'est pas une validation juridique.** Il relève des écarts entre ce que les textes publiés affirment et ce que fait le code. Il liste aussi ce qu'une personne habilitée doit fournir ou approuver. Aucune signature, certification ni attestation n'est produite ici.

## 1. Pages existantes

| Page | Fichier | Date affichée | Constat |
|---|---|---|---|
| Politique de confidentialité | `src/pages/public/Privacy.tsx` | « 5 mars 2026 » | Texte en dur, en français seulement, sans référence au droit guinéen. Plusieurs affirmations sont inexactes (section 2). |
| Conditions générales d'utilisation | `src/pages/public/Terms.tsx` | — | Pas d'identification de l'éditeur, pas de droit applicable, pas de tribunal compétent, pas de contact. |
| Mentions légales | **absente** | — | Ni éditeur, ni immatriculation, ni directeur de publication, ni hébergeur, ni contact. |
| Consentement aux cookies | `src/components/privacy/CookieConsentBanner.tsx`, `ConsentManager.tsx` | — | Existe ; le retrait du consentement est testé (`ConsentManager.withdrawal.test.tsx`). |

## 2. Écarts entre la politique de confidentialité et le code

| Affirmation publiée | Constat dans le code (`main`, 2026-12-16) | Gravité |
|---|---|---|
| « Les données sensibles (santé, IBAN) sont chiffrées en AES-256 » | **Faux.** Le backend ne contient aucun chiffrement applicatif : pas d'AES, de Fernet ni de pgcrypto. `employee.bank_iban` est une colonne texte en clair. `mfa.py` le reconnaît : « there is no KMS/Fernet-style utility in this codebase yet ». Seules les **sauvegardes** sont chiffrées (B2, `deploy/vps/README.md`). | **Haute :** engagement public non tenu |
| « Santé (si activé) : allergies, contre-indications… chiffrées » | Aucun modèle de données santé ou allergies n'a été trouvé dans `backend/app/models`. | Haute : catégorie de données annoncée mais inexistante |
| « Serveurs conformes au RGPD » | La production tourne sur un VPS OVH unique. Le pays du centre de données et le contrat de sous-traitance ne sont pas documentés dans le dépôt. | Moyenne : à documenter |
| « Chaque accès ou modification est tracé (IP, utilisateur, horodatage) » | Un journal d'audit existe (module `audit`), mais il n'a pas été vérifié que **chaque lecture** est tracée. | À vérifier |
| « Obtenir une copie de vos données (disponible dans vos paramètres) » | La route `export_user_data` existe (`core/rgpd.py`). | Conforme sur le principe |
| Droits « conformément au RGPD » | Aucune mention de la loi guinéenne sur la protection des données personnelles ni d'une autorité guinéenne. | À trancher par un juriste |
| « Contacter le DPO de votre établissement » | Le DPO ou la personne de contact de l'**éditeur** n'est pas nommé. | Moyenne |

**Recommandation :** corriger la page avant toute diffusion commerciale. Deux voies possibles : retirer les affirmations fausses, ou développer réellement le chiffrement annoncé, ce qui est un changement sécurité à planifier. La rédaction finale revient à une personne habilitée. Ce document ne modifie pas la page.

## 3. Autres constats liés à la conformité

- **IA et données de mineurs :** en mode `dsig_only`, le serveur refuse de démarrer sans `DSIG_AI_SYNTHETIC_DATA=1` tant que l'analyse d'impact (DPIA) n'est pas validée (`backend/app/core/config.py`). L'IA ne doit donc pas être vendue comme utilisable sur des données réelles d'élèves avant cette validation.
- **Contact dans la documentation API :** OpenAPI renvoie vers `https://schoolflowpro.com/support`, un ancien domaine (`API_REFERENCE.md`).
- **Notifications :** les relances automatiques sont désactivées par défaut. Les canaux WhatsApp, push, SMS et e-mail dépendent de comptes tiers à contractualiser.
- **Paiements Mobile Money :** le code des passerelles CinetPay, PayTech, Wave et Orange Money existe, mais **aucun appel réel à un opérateur** n'a été fait. Les contrats opérateurs et les essais en bac à sable sont à obtenir.

## 4. Informations et approbations humaines manquantes

| # | Élément | Qui | Bloque |
|---:|---|---|---|
| 1 | Identité de l'éditeur : raison sociale, forme, immatriculation (RCCM), siège, directeur de publication, contact | Direction DSIG | Mentions légales, CGU, documents commerciaux |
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

## 5. Ce qui n'a pas été fait

- Aucune page publique n'a été modifiée.
- Aucun avis juridique n'a été demandé ni simulé.
- Les textes des CGU et de la confidentialité n'ont pas été comparés à la loi guinéenne : cela relève d'un juriste.
