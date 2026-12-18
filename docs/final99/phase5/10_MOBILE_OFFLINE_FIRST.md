# 10 — Mobile et hors ligne (P520, P521)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé, lecture du code et des preuves existantes.

| Test | Type | Statut |
|---|---|---|
| Parcours 10 et 11 (hors ligne, émulation Playwright) | simulé | PASS (phase 4) — **ne vaut pas test sur appareil** |
| Android réel | réel | **non exécuté** — prévu le 18-12 par le propriétaire |
| iPhone réel | réel | non exécuté (aucun appareil) |
| Réseau lent, changement d'utilisateur ou d'établissement, purge du cache sensible | — | non exécutés en phase 5 |

## Protocole Android (propriétaire, 18-12)

Noter : modèle, version d'Android, navigateur et version, réseau (Wi-Fi / 4G). Utiliser **uniquement** les comptes de **recette ou de démo** (données fictives), jamais la production.
1. Ouvrir l'application, « Ajouter à l'écran d'accueil » ; relancer depuis l'icône. → icône et ouverture plein écran ?
2. Se connecter avec un compte enseignant, puis administrateur. → menus du rôle visibles, rien de coupé ?
3. Page Scan : autoriser la caméra, scanner un badge imprimé. → élève reconnu ?
4. Faire l'appel d'une classe, **passer en mode avion**, enregistrer l'appel. → message « hors ligne » ?
5. Fermer l'application, la rouvrir en mode avion. → l'appel est-il toujours en attente ?
6. Réactiver le réseau. → synchronisation ; vérifier sur ordinateur que l'appel apparaît **une seule fois**.
7. Se déconnecter, se reconnecter avec un autre compte. → aucune donnée du compte précédent visible ?
8. Lisibilité : textes, boutons, tableaux sans débordement horizontal.
Pour chaque étape : OK / KO + capture d'écran (sans nom réel d'élève).
