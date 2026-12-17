# 18 — Score sur preuves (grille de la phase 4)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).
- Points accordés **uniquement** sur preuve exécutée. Grille propre à la phase 4 : **non comparable** aux scores précédents (68/100 de `BASELINE-2026-12-04`, 77 de la phase 2), calculés avec d'autres grilles.

| Axe | Max | Note | Justification (preuves) | Points perdus faute de preuve |
|---|---:|---:|---|---|
| Fonctionnalités | 20 | 14 | 70 parcours réels ; LMD ; finance anti-IDOR ; badges | Mobile Money réel, envoi réel, RH/paie non qualifiés |
| Qualité | 15 | 12 | CI 6/6 ; 0 erreur TS ; 5077 tests backend ; balayage des menus | relecture humaine ; 3 signalements non expliqués |
| Sécurité | 15 | 10 | RLS FORCE 138 tables ; 10 parcours anti-IDOR ; Vite corrigé ; limite de connexion vérifiée | pas d'intrusion externe ; 2 alertes modérées ; pas de relecture signée |
| Performance | 10 | 4 | p95 < 1 s jusqu'à 25 utilisateurs | 50 non tenu, 100 en échec ; pas de nouvelle mesure |
| Données / IA | 10 | 4 | NUMERIC ; totaux vérifiés ; mode sans IA | DPIA ; IA externe par défaut ; lacune RGPD |
| Infra / PRA | 10 | 7 | sauvegardes chiffrées ; restauration REC 48 s ; **restauration B2 réussie le 17-12 (RTO 19 s, RPO 17 h)** ; mises à jour REC chronométrées ; **e-mail d'alerte reçu par le propriétaire le 17-12** | alerte sur panne simulée non jouée ; fichiers déposés non restaurés ; hôte unique mutualisé |
| UI / mobile | 10 | 6 | balayage 8 rôles ; écrans 390 px | aucun appareil réel |
| Hors ligne | 5 | 2 | parcours 10 et 11 (émulation) | appareil réel |
| Commercial | 5 | 1 | benchmark sourcé ; page de confidentialité exacte | mentions légales, références, prix GNF |
| **Total** | **100** | **60** | | |

**60/100.** L'objectif de 99/100 n'est pas atteint et n'est pas revendiqué.
