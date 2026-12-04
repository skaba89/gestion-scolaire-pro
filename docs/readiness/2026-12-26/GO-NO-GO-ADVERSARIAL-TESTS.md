# Qualification adversariale GO/NO-GO du 26 décembre

Ce lot apporte **11 tests déterministes supplémentaires** sur le
`evaluate_demo_gate.py` déjà fusionné.

## Risques contrôlés

- Aucun des neuf critères `ci`, `p0_security`, `tenant_isolation`,
  `business_restore`, `financial_integrity`, `demo_e2e`,
  `no_real_messages`, `rollback` et `demo_environment` n'est facultatif.
- Un statut approximatif (`pass`, `PASS `, booléen) reste bloquant.
- Une référence vide ou trop courte ne constitue pas une preuve.
- Les preuves associées à un autre commit sont toutes bloquées.
- Les contrôles de péremption tiennent exactement la fenêtre de 72 h
  et restent cohérents entre fuseaux horaires.
- Une date invalide ou un manifeste sans objet `checks` ne peut jamais
  produire une décision GO.

## Limites

Ces tests utilisent exclusivement des manifests **fictifs**. Ils ne
vérifient pas l'authenticité des URLs de preuve et ne sauraient établir
qu'un contrôle CI ou une restauration a réellement eu lieu. Le passage
du gate à `GO_DEMO` est une qualification de **démonstration isolée**,
jamais une autorisation de production.

## Exécution

```bash
python3 -m unittest discover -s scripts/readiness -p 'test_demo_gate_adversarial.py' -v
```

La CI backend lance ces tests via le wrapper
`backend/tests/test_institutional_gate_adversarial_contract.py`.
