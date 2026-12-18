# 17 — GO / NO-GO par périmètre

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| Périmètre | Décision | Conditions / blocages |
|---|---|---|
| Démo privée | **GO** | instance de démo isolée, données fictives ; ne pas présenter le sandbox Mobile Money comme réel |
| Présentation officielle (26-12) | **GO sous conditions** | RC3 qualifiée ; discours conforme à `docs/v28` requalifiée ; ni envoi réel, ni transaction réelle, ni client cité |
| Recette utilisateur (UAT) | **GO sous conditions** | sur la REC RC3 ; testeurs humains ; `reviewed_by` rempli par un humain |
| Pilote avec un établissement réel | **NO-GO** | mentions légales et contrat ; décisions RGPD ; alerte sur panne simulée (canal d'alerte et restauration B2 prouvés le 17-12) ; mise en production RC3 autorisée ; test sur appareil réel |
| Production générale | **NO-GO** | idem pilote + performance au-delà de 25–50 utilisateurs simultanés |
| Commercialisation entreprise | **NO-GO** | aucune référence client ; DPIA ; test d'intrusion externe ; dimensionnement |
