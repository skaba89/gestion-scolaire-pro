# 08 — IA et DSIG AI Gateway (P511, P512, P513)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé ; analyses statiques et tests ciblés en conteneur bridé (`--network none --cpus 1 --memory 1500m`, image `gsp-rec-api:b4981d78`).

## État réel

| Environnement | Mode | Constat |
|---|---|---|
| PROD | `AI_PROVIDER_MODE` absent → `external` | **aucune clé de fournisseur ni passerelle configurée** (présence vérifiée sans lire les valeurs) : assistant indisponible, **aucune donnée envoyée à une IA**, mode sans IA actif |
| DÉMO | passerelle DSIG `dsig-ai-gateway:demo-gsp-20261217` + `ollama-cpu:0.40.22`, modèle `gsp-qwen3:1.7b` | voir P511 |
| Code | `external` (Groq puis replis) ou `dsig_only` (passerelle seule, refus de démarrer sans passerelle) | `backend/app/core/config.py:444-509` |

## P511 — délai dépassé au démarrage de llama-server (démo)

Source : session « Modèles Ollama de dsig-ai-gateway » (annexe A5 ; extraits de journaux non conservés, conteneur recréé).
- 17-12 à 12 h 21 UTC : 503 après 110,8 s ; Ollama abandonne le chargement à la coupure de 110 s de la passerelle.
- Contexte : swap pleine, pression mémoire (PSI full 20 %), E2E et analyse disque en parallèle. **Cause probable : pression mémoire de l'hôte — non prouvée.**
- Correction par la session IA à 14 h 26 UTC (nouvelle passerelle qui recontrôle la mémoire, refus 503 immédiat sous 2 824 Mio disponibles) ; depuis : 5 chargements en 5,1–6,6 s, aucun délai dépassé, aucun OOM.
- La phase 5 n'a touché à aucun conteneur IA.

## P512 — mode sécurisé

- **#826** : plus d'e-mail dans les journaux IA ; une erreur du fournisseur n'est plus renvoyée au client.
- `POST /ai/audit` accepte un `data` arbitraire du client ; le composant `AIAuditButton` n'est importé nulle part (code mort côté interface) : à retirer ou à restreindre avant toute activation.
- Recommandation (décision) : `AI_PROVIDER_MODE=dsig_only` pour les données scolaires, DPIA avant toute activation en production.

## P513 — calculs financiers

L'assistant ne dispose d'aucun outil de calcul : il génère du texte libre. La session IA a observé une erreur de soustraction (2 500 000 − 1 750 000 → « 250 000 GNF », 2 fois sur 2). **Exigence** : les montants (ex. dû 1 500 000, payé 950 000, solde 550 000 GNF) doivent venir de requêtes SQL / code déterministe ; le modèle ne fait que reformuler. Non implémenté.

L'IA ne prend aucune décision sur les élèves, notes ou sanctions (aucun endpoint d'écriture). DPIA : non rédigée.
