# P511 — constats transmis par la session « Modèles Ollama de dsig-ai-gateway » (17-12, vers 20 h UTC)
Source : message inter-session ; extraits de journaux non conservés (conteneur recréé), preuves dans ~/dsig-ai-qualification-20261217/.
- 12:21 UTC : appel gsp-qwen3:1.7b via gsp-demo-ia-gateway-1 → 503 après 110,8 s ; llama-server écoutait dès 12:21:39 mais Ollama abandonne à 12:23:19 (« client connection closed before llama-server finished loading ») = coupure passerelle 110 s. Aussi « timed out waiting for llama-server », 499 après 2 min.
- Contexte : swap plein 4095/4095 Mio, PSI mémoire full avg60 20 %, E2E GSP + scan disque en parallèle. Pas d'OOM à ce moment. Cause probable : pression mémoire de l'hôte — NON prouvée (part swap/disque/CPU non isolée).
- Facteur aggravant (code) : ancienne passerelle ne recontrôlait pas la mémoire après déchargement.
- OOM kill distinct 13:18–13:22 pendant un banc (cache d'invites non plafonné).
- Échec « 5 min 20 s » : session « DSIG AI Gateway, ressources VPS ».
- Correctif 14:26 UTC : ollama-cpu:0.40.22 + dsig-ai-gateway:demo-gsp-20261217 ; depuis, 5 chargements en 5,1–6,6 s, 0 délai dépassé, oom_kill 0 ; refus 503 immédiat si modèle non chargé et < 2824 Mio disponibles.
- Réglages : API GSP DSIG_AI_TIMEOUT_SECONDS=120 ; passerelle AI_TIMEOUT_S=110, HOST_RESERVE_MIB=1024, RATE_MIN_INTERVAL_S=2 ; Ollama KEEP_ALIVE=5m, NUM_PARALLEL=1, MAX_LOADED_MODELS=1, LLAMA_ARG_CACHE_RAM=256, OLLAMA_LOAD_TIMEOUT par défaut.
- Remarque : le modèle calcule mal (2 500 000 − 1 750 000 → « 250 000 GNF », 2 fois sur 2) → les calculs financiers doivent être déterministes (P513).
- Portée : démo (gsp-demo), pas la production (production en mode AI_PROVIDER_MODE=external par défaut, à vérifier).
