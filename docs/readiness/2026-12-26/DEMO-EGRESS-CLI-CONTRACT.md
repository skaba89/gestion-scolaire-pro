# Démonstration : comportement réel du programme de prévol

Sept tests en sous-processus contrôlent les codes retour réels de
`check_demo_egress_inventory.py` :
- 0 : inventaire fictif conforme (PASS_DECLARATIVE seulement) ;
- 1 : fournisseur réel / sortie réseau non attestée (BLOCKED) ;
- 2 : JSON invalide, champ de secret non prévu ou fichier absent (INVALID).

Commande :

```bash
python3 -m unittest discover -s scripts/readiness -p 'test_demo_egress_cli.py' -v
```

Le wrapper pytest backend rend les tests obligatoires dans la CI existante.
**Aucune preuve opérationnelle d'absence de trafic n'est produite** :
la revue des règles firewall et un test sentinelle indépendant restent
obligatoires. Données fictives, pas d'accès externe, pas de production.
