# FINAL99 V3 — rapport IA (25-12-2026)

## Architecture réellement constatée

- L'API de la DEMO est en mode `dsig_only` et appelle la passerelle locale `ia-gateway`, qui dépend de l'Ollama local (`gsp-qwen3:1.7b`). Elle envoie uniquement des données synthétiques (`DSIG_AI_SYNTHETIC_DATA=1`).
- Ollama n'est exposé sur aucun port public.
- **DSIG AI Gateway (Contabo)**, joint par le relais `dsig-gsp-ai-relay` :
  - `healthz` 200 et `readyz` 200, modèle `qwen3:8b` ;
  - mais la clé de la DEMO est refusée (401) et `/v1/chat/stream` n'existe pas (404) ;
  - la DEMO ne peut donc pas l'utiliser aujourd'hui.

## Mesures depuis la DEMO, de bout en bout (connexion puis `/ai/chat/stream`)

| Cas | Résultat |
|---|---|
| Question rédigée, moteur arrêté | « Le service IA local est indisponible », en 0,3 s, sans erreur 500 (V2-022) |
| Question rédigée, après relance | premier octet en 10,0 s, réponse complète en 10,7 à 11,6 s, en français |
| Aide à la navigation (règles) | 0,1 s |
| `simulation frais=1500000 GNF; remise=0 GNF; payé=950000 GNF` | « Reste à payer : 550 000 GNF », exact, calculé en `Decimal` par `ai_business_assistant._simulate`, sans le modèle |
| Statistiques réelles demandées | refus explicite d'inventer des chiffres |

## Non exécuté dans cette vague

Annulation de requête, reconnexion SSE et timeout forcé. Les tests de la CI couvrent la route de streaming, mais ces cas n'ont pas été rejoués en DEMO.
