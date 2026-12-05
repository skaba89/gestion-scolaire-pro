# Démonstration du 26 décembre — prévol anti-envoi réel

Ce lot introduit un contrôle **hors ligne et déclaratif** de l'inventaire de
la démonstration. Il ne consulte ni fournisseur, ni réseau, ni variables
d'environnement de production. Il ne prouve pas l'absence réelle d'egress.

Le fichier d'entrée doit être un JSON sans secret comprenant :

```json
{
  "environment": "isolated_demo",
  "data_kind": "synthetic",
  "network_egress_blocked": true,
  "smtp_mode": "mock",
  "sms_mode": "mock",
  "whatsapp_mode": "mock",
  "mobile_money_mode": "mock",
  "tenant_keys": ["school-a", "school-b"],
  "test_sentinel_evidence": "https://example.invalid/sentinel-proof"
}
```

Le lien est fictif et ne doit pas servir de preuve. L'exploitant doit
joindre les résultats effectifs des tests sentinelles, les règles de sortie
du réseau démo et l'absence d'identifiants d'envoi réels.

Commande : `python3 scripts/readiness/check_demo_egress_inventory.py --inventory /tmp/demo-inventory.json`.

Codes 0 = PASS_DECLARATIVE, 1 = BLOCKED, 2 = INVALID. **PASS_DECLARATIVE ne
suffit jamais à satisfaire `no_real_messages` dans GO_DEMO.** Les tests
ne vérifient que le contrat de données et non la sécurité du déploiement.
Aucune modification de production, de CI ou d'authentification.
