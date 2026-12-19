# P615 — Benchmark concurrentiel (sources publiques, daté)

- **Date de collecte** : 2026-12-19. Sources : pages publiques des éditeurs, consultées le jour même.
- **Nature des données** : ce sont des **affirmations commerciales des éditeurs**, non vérifiées. Aucun produit n'a été testé et aucun éditeur ni établissement n'a été contacté.
- **Prix** : les prix des concurrents sont repris tels qu'ils sont affichés publiquement, à titre d'information. **Aucun prix de Gestion Scolaire Pro n'est proposé ni publié ici**, car la tarification relève d'une décision du propriétaire.
- **Colonne GSP** : elle reprend l'état **qualifié** du produit (phase 6), sans revendication non prouvée.

## 1. Concurrents relevés

| Produit | Origine / pays affichés | Fonctions annoncées (page publique) | Tarif affiché | Taille revendiquée | Source |
|---|---|---|---|---|---|
| KharanHub | Guinée (montants en GNF) | Inscriptions, notes, bulletins, appel, frais en GNF (espèces, Mobile Money, opérateurs non nommés), journal d'audit ; même application sur ordinateur et mobile | non affiché (démonstration gratuite) | non indiquée | https://kharanhub.com/ |
| Novacole | 7 pays, dont la Guinée | Inscriptions, notes, bulletins, certificats, absences, Mobile Money parents, SMS et push, **saisie des notes hors ligne**, application Android, **assistant IA**, comptabilité et fiscalité (pack Full) | par élève et par an, HT : 200 / 400 / 600 F CFA selon le pack ; 3 mois gratuits | plus de 190 établissements, plus de 83 700 élèves | https://novacole.com/ |
| Yalas School System | 14 pays (offre Yalas globale), dont la Guinée | Notes, bulletins, frais, Mobile Money (Orange Money, Wave, MTN MoMo, Moov), reçu numéroté, **saisie hors connexion** puis envoi au retour du réseau, Android | non affiché (essai de 33 jours) | non indiquée | https://yalas.net/ |
| EducGest | Bénin (Afrique, sans pays listés) | Notes, bulletins, absences, emplois du temps, échéanciers, caisse, Mobile Money (MTN, Moov, Wave, Orange, FedaPay), reçus QR, relances SMS et WhatsApp (SMS « en maintenance »), portail parent, PWA, site vitrine, modules cantine, transport et paie | 5 999 et 12 000 F CFA/mois ; Enterprise sur devis | non indiquée | https://educgest.com/ |
| Kalanso | Guinée (selon un moteur de recherche) | **Non vérifiable** : la page ne s'affiche pas sans JavaScript | — | — | https://kalanso.base44.app/ |

Autres acteurs cités sans vérification (résultats de recherche) :
- EduGest (Guinée) ;
- EDU SMART GUINÉE (entreprise guinéenne, Orange Money) ;
- KiboERP (Abidjan, Dakar, Bamako, Ouagadougou ; SYSCOHADA) ;
- AppAcademia et Prosoft Africa (Cameroun) ;
- SIMS Plus (PWA, IA) ;
- My School Suite (gratuit, Afrique de l'Ouest).

## 2. Comparaison fonctionnelle (état prouvé de GSP)

| Capacité | Concurrents (affirmé) | GSP (état réel) |
|---|---|---|
| Notes, bulletins, présences | tous | présent, couvert par les tests CI (5 098 tests PostgreSQL verts sur `48a226a`) |
| Mobile Money | KharanHub, Novacole, Yalas, EducGest | **code présent, aucune transaction réelle qualifiée** (P611 bloqué : contrats et identifiants de sandbox) |
| SMS / WhatsApp | Novacole (SMS), EducGest (SMS + WhatsApp) | **code présent, aucun envoi réel qualifié** (P612 bloqué : accord, opt-in) |
| Hors ligne | Novacole (notes), Yalas (notes, appel), EducGest (consultation) | appel et notes hors ligne, file d'envoi et purge à la déconnexion (code) ; **essais sur appareil en attente** (`14_MOBILE_OFFLINE_FIRST.md`) ; base locale non chiffrée (constat P608) |
| Application mobile | Android ou PWA chez la plupart | PWA + application Capacitor (`com.schoolflow.pro`) ; non qualifiée sur appareil |
| Assistant IA | Novacole, SIMS Plus | présent, **désactivé en production** (aucun fournisseur) ; constats IA-1 et IA-2 à corriger avant activation (`12_DSIG_AI_GATEWAY.md`) |
| Comptabilité SYSCOHADA | Novacole (pack Full), KiboERP | non qualifiée dans GSP (livrable `19_FINANCE_RH_SYSCOHADA.md` non produit) |
| Badges / borne d'entrée | non relevé chez les concurrents vérifiés | scan de badges et borne (kiosque) présents |
| Isolation entre établissements | EducGest : « base cloisonnée » (affirmé) | RLS PostgreSQL forcée, tests d'isolation en CI (constat vérifiable dans le dépôt) |
| Exports ministère | non relevé | exports ministère présents (`/analytics/ministry-export/csv/`) |
| Chaîne de livraison | non publique | images signées par attestations (SBOM, provenance) après CI verte (#837, `06_CICD_CONTAINER_REGISTRY.md`) |

## 3. Lecture

1. **Le minimum attendu du marché** est le Mobile Money (Orange Money et MTN en Guinée), le hors ligne, Android ou PWA, et les relances SMS ou WhatsApp. Sur ces quatre points, GSP a le code mais **aucune preuve réelle**. C'est l'écart commercial principal, et il dépend de décisions et de contrats (P611, P612), pas de développement.
2. **Différenciation possible**, à condition de la prouver avant de l'annoncer :
   - isolation par établissement démontrable ;
   - traçabilité de la livraison ;
   - badges et borne ;
   - exports ministère ;
   - IA via une passerelle maîtrisée (`dsig_only`).
3. **Prix du marché observés** : les modèles sont à l'élève et à l'année (Novacole) ou au forfait mensuel (EducGest), avec un essai gratuit de 1 à 3 mois quasi systématique. Le choix d'un modèle pour GSP est une **décision du propriétaire** : aucune recommandation chiffrée n'est faite ici.
4. **Revendications à ne pas reprendre** tant qu'elles ne sont pas prouvées : « Mobile Money en production », « hors ligne testé sur Android », « conforme RGPD », « hébergé en … », taille de parc.

## 4. Limites

- Une seule journée de collecte : les pages évoluent.
- Les affirmations des éditeurs ne sont pas vérifiées et aucun essai de produit n'a été fait.
- La recherche est faite depuis un moteur américain : les acteurs guinéens sans site indexé sont absents.
- Kalanso n'a pas pu être lu.

## 5. Décisions requises

1. Positionnement et modèle de prix (aucune publication sans accord).
2. Priorité des preuves à obtenir avant toute démarche commerciale : Mobile Money (contrats), SMS et WhatsApp (accord, opt-in), tests sur appareil Android.
3. Accord éventuel pour tester des produits concurrents par leurs essais gratuits, avec un compte fictif, sans contact commercial.
