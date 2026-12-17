# Présentation institutionnelle — ministère, inspection, partenaires

> Trame V28 du 2026-12-16, environ 20 minutes. Ton factuel : un ministère attend des preuves, pas des promesses. Aucune homologation, certification ni validation officielle n'est revendiquée.

## 1. Enjeu (3 min)

Des données scolaires fiables et à jour, de l'établissement jusqu'au niveau national, sans exposer les données des mineurs.

## 2. Ce que fait la plateforme (5 min)

- Gestion d'un établissement : scolarité, présences, notes, bulletins, finances (hors Mobile Money, non disponible), communication (sans envoi réel de SMS ou WhatsApp à ce jour).
- Neuf profils, de la maternelle à l'université (LMD).
- Des rôles institutionnels existent dans le code : ministère, inspection nationale, direction régionale, préfecture, commune. Ils servent à une lecture consolidée. *Non démontrés en V27.*
- Écran « Rapports ministère » (`ministry-reporting`). *Non démontré en V27.*

## 3. Garanties techniques et leurs preuves (6 min)

| Garantie | Mise en œuvre | Preuve | Limite actuelle |
|---|---|---|---|
| Isolation entre établissements | RLS PostgreSQL forcée, rôle applicatif sans contournement | Preuves RLS du 14-12 ; scénario V27 n° 16 | Relecture humaine attendue |
| Contrôle des accès | 16 rôles, permissions vérifiées par le serveur, double authentification | `security.py`, `PERMISSIONS_MATRIX.md` | — |
| Traçabilité | Journal d'audit | Module `audit` | Couverture des lectures non vérifiée |
| Continuité | Sauvegardes quotidiennes chiffrées hors site, exercice de restauration | `BACKUP_RESTORE_REPORT.md` (recette, 14-12) | Relecture humaine attendue ; un seul serveur |
| Confidentialité des échanges | HTTPS/TLS ; sauvegardes hors site chiffrées | `deploy/vps/README.md` | **Pas de chiffrement applicatif des données en base** |
| Souveraineté et IA | Passerelle IA locale DSIG, sans fournisseur externe en mode `dsig_only` | `config.py` | Mode par défaut du code : `external` (à fixer explicitement) ; données fictives seulement jusqu'à la DPIA |
| Réseau faible | Appel hors ligne, sans doublon | Scénario V27 n° 18 | Testé en navigateur émulé, pas sur des appareils réels |

## 4. Ce qui reste à faire avant un déploiement à grande échelle (4 min)

- Capacité de charge à qualifier, avec un dimensionnement représentatif. Dernières mesures de recette (non qualifiées, hors production) : p95 d'environ 1 s à 50 utilisateurs simultanés, dégradation nette à 100. Aucune capacité n'est garantie.
- Un seul serveur aujourd'hui : la haute disponibilité n'est pas en place.
- Validations humaines : DPIA, cadre juridique guinéen, homologation éventuelle (voir [CONFORMITE_ET_APPROBATIONS.md](CONFORMITE_ET_APPROBATIONS.md)).
- Pilote encadré : périmètre signé, revue sécurité distincte (voir `docs/readiness/2026-12-26/GO-NO-GO.md`).

## 5. Proposition (2 min)

Un pilote sur quelques établissements volontaires, avec des indicateurs convenus à l'avance. `[À COMPLÉTER : interlocuteurs, calendrier, cadre]`
