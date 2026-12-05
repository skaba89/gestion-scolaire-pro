# Contrat CLI — décision institutionnelle GO/NO-GO

Huit tests vérifient la commande existante `evaluate_demo_gate.py` :
- entrée synthétique complète → code 0 et GO_DEMO, jamais GO production ;
- absence de preuve, défaut P0 ou commit différent → code 1 / NO_GO ;
- JSON invalide, identifiant de contrôle inconnu, SHA invalide, fichier absent
  → code 2 / INVALID_INPUT.

Exécution : `python3 -m unittest discover -s scripts/readiness -p 'test_institutional_gate_cli_contract.py' -v`.

Le wrapper backend exécute automatiquement ces tests dans la CI sans
modifier `.github/workflows/`. Les références `example.invalid`
sont volontairement fictives : cette suite ne vérifie pas l'authenticité
des liens de preuve. Elle ne peut autoriser une démonstration réelle.

Fusion seulement après six jobs CI verts et revue humaine. Aucune
modification des dépendances, rôles, schémas ou configurations de production.
