# 09 — Qualification fonctionnelle (P514 à P519)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé, lecture du code et des preuves existantes. — détail : annexe A4 (statuts établis par lecture du code et des tests ; aucun nouveau test exécuté).

| Module | Terminé (testé) | Partiel | Absent |
|---|---|---|---|
| Mobile Money | initiation, webhooks signés (CinetPay, PayTech, Wave), idempotence, concurrence, échecs, reçus — **en bac à sable / simulation** | Orange (contrôle par appel, pas de signature) ; réconciliation CinetPay seule, désactivée par défaut | **remboursement** ; MTN direct ; aucune transaction réelle |
| WhatsApp / SMS | relances, déduplication, nouvelles tentatives, statuts — **simulé** | SMS seulement en repli | opt-in WhatsApp, « STOP » ; tests de rollback et de fermeture de session |
| Finance | facturation, échéanciers, paiements partiels, impayés, compte famille, annulation | exports FEC/Sage/Ciel générés dans le navigateur (comptes à valider par un expert-comptable) | bourses, clôtures, états financiers, **SYSCOHADA** |
| RH / paie | personnel, congés, heures enseignants, historique, permissions | fiche de paie = saisie manuelle du brut/net | calcul de paie, bulletin PDF, présences du personnel |
| Scolarité | LMD (UE/ECUE, crédits, compensation, rattrapage), admissions, inscriptions, cycles, bulletins | formation pro (profil seulement) ; décision du conseil = texte libre | délibérations/jury, diplômes ; **aucun E2E primaire/lycée** |
| Services | bibliothèque, stocks, emploi du temps, e-learning, messagerie | équipements (réservations) | cantine, transport, internat |

**Promesses trompeuses à retirer avant le 26-12** : valeurs inventées du tableau de décision (**#828**) ; interrupteur « Carte bancaire via Stripe » (règle n° 8) ; FAQ « hébergé en Europe, chiffré au repos » contredite par la page Confidentialité et la page d'accueil (« hébergé en France ») ; `STATUT_ACTUEL.md` (« Mobile Money et SMS en production »). Les trois derniers touchent la finance ou plus de 3 fichiers : plans à valider. `pricing.ts` ne promet rien de non démontré.
