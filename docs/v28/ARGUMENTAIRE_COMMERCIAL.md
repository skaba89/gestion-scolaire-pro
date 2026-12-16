# Argumentaire commercial

> Brouillon V28 du 2026-12-16. Chaque argument renvoie à une preuve. Un argument sans preuve est classé à part (« À ne pas utiliser »).

## Arguments et preuves

| Besoin du client | Argument | Preuve |
|---|---|---|
| « Nos données ne doivent pas se mélanger avec celles d'une autre école. » | Isolation par établissement dans PostgreSQL (RLS forcée), avec un rôle applicatif incapable de la contourner. | `docs/SECURITY_MODEL.md` ; preuves RLS du 14-12 (`docs/readiness/2026-12-26/WAVE-2026-12-14-RLS-EVIDENCE.md`, relecture humaine attendue) ; scénario V27 n° 16 |
| « Le réseau coupe souvent. » | L'appel se fait sans réseau et s'envoie seul au retour, sans doublon. Si la session a expiré, les saisies sont gardées sur l'appareil. | Scénario V27 n° 18 ; PR #809, #810, #814 |
| « Nous avons du mal à suivre les impayés. » | Factures, échéanciers, encaissements, reçus familiaux, situation par famille. | Scénarios V27 n° 10 à 12 |
| « Les parents ne sont pas informés. » | Portail parent (notes, absences, factures) et annonces ciblées. | Scénarios V27 n° 13 et 14 |
| « Nous avons plusieurs sites. » | Offre Entreprise : plusieurs établissements, vue consolidée, chacun isolé. | Scénario V27 n° 16 |
| « Nous sommes une université. » | Profil université : semestres, crédits LMD, terminologie « étudiant ». | `education_catalog.py` ; non joué en V27 |
| « Et si l'IA ne marche pas ? » | Le logiciel fonctionne entièrement sans IA. | Règle de conception ; scénario V27 n° 17 |
| « Le prix ? » | Toutes les fonctions dans toutes les offres, 30 jours d'essai, paiement en GNF. | `plan_catalog.py` |

## Réponses aux objections

- **« C'est en ligne, donc dépendant d'Internet. »** L'appel fonctionne hors ligne. Les autres écrans ont besoin du réseau et le disent clairement ; ils ne chargent pas sans fin.
- **« Qui voit nos données ? »** L'établissement et les comptes qu'il crée, selon leur rôle. Le support de la plateforme y accède par une session d'assistance marquée comme telle dans le jeton (`impersonated_by`) ; la traçabilité complète de ces sessions reste à vérifier. `[À COMPLÉTER : engagements contractuels de l'éditeur]`
- **« Pouvons-nous récupérer nos données ? »** Oui. Un export des données personnelles existe (`core/rgpd.py`). Les modalités de réversibilité contractuelle restent à rédiger.

## À ne pas utiliser (pas de preuve à ce jour)

- « Paiement Mobile Money intégré » : le code existe, mais il n'a jamais été essayé avec un opérateur réel.
- « Données de santé chiffrées en AES-256 » : faux à ce jour.
- « Certifié », « homologué », « conforme » à une norme : aucune certification.
- « Supporte N utilisateurs simultanés » : charge non qualifiée.
- « Application iPhone ou Android testée » : seule une émulation navigateur a été faite.
