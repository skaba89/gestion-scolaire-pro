# 05 — Sécurité et gouvernance des données (P504, P505)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé ; analyses statiques et tests ciblés en conteneur bridé (`--network none --cpus 1 --memory 1500m`, image `gsp-rec-api:b4981d78`).

## Sécurité (P505) — revue de code statique

Le dépôt est **public** : le détail des défauts non corrigés (scénarios, fichiers, lignes) est conservé **hors dépôt**, sur le VPS (`~/gsp-rec/evidence/phase5-20261217/P505_securite.md`, accès restreint). Seul le résumé figure ici.

| Domaine | Résultat | Type de preuve |
|---|---|---|
| Fichiers déposés | **1 défaut P0** (type enregistré = type déclaré) — **prouvé par test**, corrigé dans **#829** ; durcissement nginx de `/minio-proxy/` (nosniff, sandbox) à faire (infra, accord) | test réel |
| MFA, inscription publique, attribution de rôles | **3 défauts P1** déduits du code | statique, non exécuté |
| XSS divers, CSP, limites de débit, rejeu TOTP, rotation du jeton de rafraîchissement, énumération au login, secrets hérités dans `scripts/` | 14 points P2 | statique |
| CSRF | non applicable (jeton en en-tête, aucun cookie) | statique |
| Injection SQL | 130 `text(f"…")` : fragments constants ou colonnes en liste blanche | statique |
| IDOR | aucun défaut sur l'échantillon ; tests `test_cross_tenant_fk_refs.py`, parcours 24–33 | tests existants |
| Récupération de compte | jeton 32 octets, 15 min, usage unique | statique |

Aucune certification n'est revendiquée. **Dossier de pentest externe** prêt (périmètre : recette uniquement, deux établissements fictifs, comptes par rôle, règles d'engagement compatibles avec le VPS mutualisé) — à transmettre au prestataire choisi par le propriétaire.

## Données des mineurs (P504) — annexe A1

- **Lacune confirmée** : l'anonymisation part toujours d'un compte utilisateur ; un élève inscrit sans compte n'est jamais atteint (le test xfail strict lève `AttributeError` : `anonymize_student` n'existe pas).
- L'export RGPD ne renvoie que les données de la personne connectée (ni l'administration ni le représentant légal ne peuvent exporter les données d'un élève).
- Même pour un élève avec compte, la photo, la date de naissance, l'identifiant de carte et les pièces d'admission ne sont pas effacés.
- **Option recommandée techniquement (B)** : pseudonymisation étendue, conservation des factures et paiements, purge du non nécessaire, audit sans donnée personnelle, aucune migration. **Non implémentée** : décisions D1–D11 du propriétaire (durées de conservation, qui déclenche, élève actif, preuve de la demande…) — aucune règle juridique n'est décidée ici.

## Journalisation (P512)

- #826 retire l'e-mail des journaux de l'assistant IA. 22 autres journaux contiennent un e-mail (13 dans `auth.py`, 5 dans `workers/tasks.py`…) : plan à valider (authentification).

## Limites

Revue statique : aucun test d'intrusion, aucune requête vers la recette ou la production. F1 n'a pas été exploité dans un navigateur.
