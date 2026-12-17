# Argumentaire commercial

> Brouillon V28 du 2026-12-16. Chaque argument renvoie à une preuve. Un argument sans preuve est classé à part (« À ne pas utiliser »).

## Arguments et preuves

| Besoin du client | Argument | Preuve |
|---|---|---|
| « Nos données ne doivent pas se mélanger avec celles d'une autre école. » | Isolation par établissement dans PostgreSQL (RLS forcée), avec un rôle applicatif incapable de la contourner. | `docs/SECURITY_MODEL.md` ; preuves RLS du 14-12 (`docs/readiness/2026-12-26/WAVE-2026-12-14-RLS-EVIDENCE.md`, relecture humaine attendue) ; scénario V27 n° 16 |
| « Le réseau coupe souvent. » | L'appel se fait sans réseau et s'envoie seul au retour, sans doublon. Si la session a expiré, les saisies sont gardées sur l'appareil. | Scénario V27 n° 18 (navigateur émulé) ; PR #809, #810, #814. **À valider sur appareils réels.** |
| « Nous avons du mal à suivre les impayés. » | Factures, échéanciers, encaissements, reçus familiaux, situation par famille. | Scénarios V27 n° 10 à 12 |
| « Les parents ne sont pas informés. » | Portail parent (notes, absences, factures) et annonces ciblées. | Scénarios V27 n° 13 et 14 |
| « Nous avons plusieurs sites. » | Offre Entreprise : plusieurs établissements, vue consolidée, chacun isolé. | Scénario V27 n° 16 |
| « Nous sommes une université. » | Profil université : semestres, crédits LMD, terminologie « étudiant ». | `education_catalog.py` ; non joué en V27 |
| « Et si l'IA ne marche pas ? » | Les fonctions scolaires ne dépendent pas de l'IA. | Règle de conception ; scénario V27 n° 17 |
| « Le prix ? » | Toutes les fonctions dans toutes les offres, 30 jours d'essai, paiement en GNF par virement. | `plan_catalog.py` ; TVA et taux à confirmer |

## Réponses aux objections

- **« C'est en ligne, donc dépendant d'Internet. »** L'appel fonctionne hors ligne. Les autres écrans ont besoin du réseau et le disent clairement ; ils ne chargent pas sans fin.
- **« Qui voit nos données ? »** L'établissement et les comptes qu'il crée, selon leur rôle. Le support de la plateforme y accède par une session d'assistance marquée comme telle dans le jeton (`impersonated_by`) ; la traçabilité complète de ces sessions reste à vérifier. `[À COMPLÉTER : engagements contractuels de l'éditeur]`
- **« Nos données sont-elles chiffrées ? »** En transit (HTTPS) et dans les sauvegardes hors site, oui. Dans la base, non : il n'y a pas de chiffrement applicatif.
- **« Combien d'utilisateurs en même temps ? »** Pas de chiffre garanti. Dernières mesures de recette (non qualifiées, hors production) : p95 d'environ 1 s à 50 utilisateurs simultanés, dégradation nette à 100. Aucune capacité n'est garantie.
- **« Pouvons-nous récupérer nos données ? »** Un export des données personnelles existe (`api/v1/endpoints/core/rgpd.py`). Les modalités de réversibilité contractuelle restent à rédiger.

## À ne pas utiliser (pas de preuve à ce jour)

- « Paiement Mobile Money intégré » : le code existe, mais il n'a jamais été essayé avec un opérateur réel.
- « Données de santé chiffrées en AES-256 », « données chiffrées en base » : faux ; il n'existe ni chiffrement applicatif ni modèle de données de santé.
- « Certifié », « homologué », « conforme » à une norme : aucune certification.
- « Supporte N utilisateurs simultanés », « utilisateurs illimités » au sens de la charge : non qualifié.
- « Application iPhone ou Android testée », « hors ligne sur tous les appareils » : seule une émulation navigateur a été faite.
- « IA souveraine » sans réserve : seulement en mode `dsig_only`, qui n'est pas le mode par défaut du code ; données fictives uniquement avant la DPIA.
- Références clients, témoignages, nombre d'établissements équipés : aucun n'est vérifiable à ce jour.
