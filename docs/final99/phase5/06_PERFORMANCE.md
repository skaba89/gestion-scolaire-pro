# 06 — Performance (P506, P507, P508)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé ; analyses statiques et tests ciblés en conteneur bridé (`--network none --cpus 1 --memory 1500m`, image `gsp-rec-api:b4981d78`).

| Élément | État | Preuve |
|---|---|---|
| Dernière mesure de charge | 15-12 : p95 < 1 s jusqu'à 25 utilisateurs ; 50 non tenu ; échec à 100 (p95 1,8–30 s) | phase 4, 09 |
| Nouvelle campagne | **non exécutée** : swap du VPS pleine, accord requis | — |
| Causes établies (profilage 15-12) | saturation du pool à 100, puis CPU de l'API ; ~20 ms fixes par requête | A2 |
| Constats de code | 16 endpoints : agrégats recalculés sans cache, exports CSV synchrones (jusqu'à 5 000 lignes), `/attendance/stats/` sans période par défaut, COUNT à chaque page, PDF dans la requête, bcrypt dans la boucle asynchrone à la connexion, 103 `async def` + SQL synchrone | A2 (statique) |
| Budget de connexions | ≈ 96 pour `max_connections=100` ; la config « B » (10+10) dépasserait 100 sans PgBouncer | A2 |
| Correctif mesuré | **#827** : `/parents/children/` 8 → 3 requêtes pour 6 enfants (constant) | test réel |
| Exports (P507) | seuls bulletins groupés et imports passent par le worker ARQ ; pas de progression, pas de purge de `jobs` | A2 |

**Objectifs P508 (p95 < 500 ms, < 0,1 % d'erreurs)** : non démontrés. Protocole prêt (A2) : recette isolée, même instantané, paliers 10/25/50/100, ordre ABBA, plafonds CPU — à lancer seulement avec accord et budget de ressources. 250 et 500 utilisateurs : hors capacité démontrée du serveur actuel.
