# Lot REC — Mesure de charge locale avec requêtes HTTP réelles

Cette commande émet **de vraies requêtes GET** vers `127.0.0.1` ou `::1`
sur un port non privilégié et **uniquement** un endpoint santé. Elle refuse
les cibles externes, les autres routes et les redirections (comptées en erreurs).
Pas de POST, aucun jeton, aucun utilisateur réel, aucune modification du serveur.

**Important** : le JSON produit est compatible avec
`evaluate_rec_performance.py`, mais l'outil ne peut pas prouver que le
service localhost est le vrai candidat REC ni que les données sont
synthétiques. Un QA doit vérifier la provenance et le candidat réellement
déployé avant toute qualification. Un test de santé n'est **pas**
une campagne de charge représentative des transactions métier.

## Usage sur une machine REC isolée et explicitement autorisée

1. Vérifier l'hôte REC, sa séparation de la prod, le digest image et son SHA.
2. Exposer uniquement le **service REC synthétique** sur le loopback local.
3. Enregistrer et conserver à part logs expurgés, configuration, identité
   du service, ressources CPU/RAM/disque/DB et heure UTC.
4. Exécuter avec le SHA exact du candidat (l'exemple ci-dessous est factice).

```bash
python3 scripts/readiness/measure_loopback_http_load.py \
  --port 8081 --path /health --requests 100 --concurrency 10 \
  --candidate-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
  --report-ref local-rec-20261206-health-run > /tmp/rec-health-report.json
python3 scripts/readiness/evaluate_rec_performance.py --report /tmp/rec-health-report.json
```

Le test ne crée ni serveur, ni données, ni environnement REC et **ne doit
jamais être exécuté contre le port d'une application de production**, même
si celle-ci est accessible en loopback. La provenance reste à vérifier.

## Campagne de charge *métier* supplémentaire obligatoire

Le dimensionnement représentatif nécessite au minimum plusieurs écoles
fictives, parcours élèves/inscriptions/factures, montée et descente de
charge, p95/p99 **par parcours**, taux d'erreurs HTTP et erreurs métier,
verrous PostgreSQL, CPU/mémoire/I/O, temps d'attente et incidents.
Préserver RLS et quotas et exclure les fournisseurs de paiement, SMS et
WhatsApp. Validation du plan et de l'environnement avant de l'exécuter.

**Décision à ce stade** : outil de mesure disponible, pas de campagne
REC validée, pas de GO_PRODUCTION ni GO_DEMO.
