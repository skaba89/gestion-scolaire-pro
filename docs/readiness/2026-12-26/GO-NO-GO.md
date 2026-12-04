# Décision de mise en démonstration — 26 décembre 2026

## Décisions distinctes

1. **GO_DEMO** : autorise uniquement une présentation sur un environnement synthétique isolé.
2. **GO_PILOT** : nécessite une revue humaine distincte, un périmètre pilote signé, la sécurité opérationnelle, la protection des données et la restauration métier.
3. **GO_PRODUCTION / NATIONAL** : non déduit du score 99/100 ni du GO_DEMO. Exige homologation contractuelle et technique applicable et dimensionnement représentatif.

## P0 bloquants de la démonstration

- Sécurité : P0 ouvert ou PR non fusionnée touchant le périmètre exposé.
- Absence d'une preuve de refus d'accès inter-tenant sur PostgreSQL à rôle restreint.
- Deux établissements fictifs non restaurés ou incohérence financière.
- Une notification susceptible de joindre une personne réelle.
- Parcours essentiel de démonstration non répété sur la version candidate.
- Absence de procédure de retour arrière ou séparation démo/production non démontrée.
- CI non verte sur le commit candidat.

Le script `scripts/readiness/evaluate_demo_gate.py` produit le verdict **conservateur** à partir de neuf preuves liées à un même SHA et fraîches de moins de 72 heures. L'outil ne teste ni l'environnement ni l'authenticité des liens : la validation humaine des documents et des logs reste nécessaire.

## Registre de décision

| Champ | Valeur |
|---|---|
| Date UTC | À compléter |
| Commit de démo | À compléter |
| Domaine de démo (sans adresse privée) | À compléter |
| Rapport de l'outil | À compléter |
| Contrôles bloquants | À compléter |
| Décision technique | NO_GO tant que preuves absentes |
| Décision humaine | À compléter |
| Responsable et relecteur | À compléter |
| Plan de retour arrière | À compléter |
| Autorisation de déploiement production | Non délivrée par ce document |

## Gel et rollback

- Gel du candidat le 24 décembre après l'évaluation et les répétitions.
- Toute correction P0 post-gel : branche spécifique, CI complète, revue humaine, nouvelle exécution des preuves sur nouveau SHA.
- Ne pas supprimer de volume ni lancer de migration contre production pour préparer une démonstration.
- Si NO_GO : démonstration limitée via enregistrement vidéo, en indiquant clairement les fonctions non qualifiées.

## Dossier attendu

Joindre les rapports CI, sécurité, RLS, restauration et finance, la répétition E2E, les preuves de simulation des envois, l'inventaire des services de démo et le plan de rollback. Exclure les données nominatives et les secrets.
