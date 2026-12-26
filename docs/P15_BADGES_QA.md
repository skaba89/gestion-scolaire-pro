# P15 — Badges scolaires : contrôle final (2026-12-26)

Données et photos fictives uniquement. Rien n'est déployé en production.

## Lots

| Lot | Contenu | PR |
|---|---|---|
| L1 | Borne : carte seule, matricule refusé | #885 |
| L2 | Le scan de la page Badges enregistre bien les sorties | #886 |
| L3 | Cycle de vie et historique des cartes | #887 |
| L4 | Impression CR80 (A4 avec repères, PVC) | #888 |
| L5 | Personnel, visiteurs, vérification (API) | #889 |
| L6 | Retards, anti-double scan, correction auditée, photo | #891 |
| L7 | Scans hors connexion, conservation d'un an | #892 |
| L8 | Écran de vérification, cartes émises, onglets | #893 |
| L6b | Notification facultative des parents | #894 |

## Parcours de bout en bout

`tests/e2e/journeys/35-badge-lifecycle.spec.ts`, en CI sur une pile réelle (RLS active) :

1. Une carte sert, le double scan est ignoré, la carte est déclarée perdue : l'ancienne est refusée à la
   borne et à la vérification, la nouvelle fonctionne, l'historique garde la carte perdue.
2. Un pointage de la borne est corrigé à l'écran ; le motif est obligatoire.
3. La borne signale la perte de connexion, puis son retour.

## Défauts trouvés par ce contrôle, et corrigés

- **Journal d'audit illisible (500)** dès qu'une entrée avait pour auteur une borne (carte refusée) ou un
  formulaire public (candidature). Le second cas existait avant P15, donc aussi en production.
- **Carte expirée dès son émission** quand l'année scolaire « en cours » est déjà terminée. Une telle carte
  est maintenant émise sans date de fin ; elle suit de nouveau l'année après réémission.

## Lisibilité du QR imprimé

Rendu d'impression des 12 cartes d'essai (QR de 16 mm), lu par `html5-qrcode`, la bibliothèque de
l'application, **sur une seule image fixe** :

| Rendu | Image nette | Image légèrement floue |
|---|---|---|
| 300 ppp, 4 formats | 43 / 48 | 48 / 48 |
| 150 ppp, 4 formats | 44 / 48 | 47 / 48 |
| 100 ppp, 4 formats | 45 / 48 | 45 / 48 |

Toutes les cartes sont lisibles à 300 ppp. Les échecs isolés ne viennent ni de la carte ni de sa marge :
le QR seul, entouré de blanc, donne des résultats du même ordre. Une borne relit l'image en continu.

## Non vérifié

- **Impression réelle** sur papier ou PVC, et lecture par une tablette ou une douchette : à faire avec
  l'imprimante de l'établissement avant toute série.
- Lecture par la caméra en E2E (le QR est transmis directement à l'API).
- Envoi réel de la file hors connexion en E2E : couvert par les tests unitaires de la file.

## À savoir avant un déploiement

1. Migrations `20261225_0001` et `20261226_0001`, après sauvegarde. Répétées sur une copie de la base de
   démonstration : 4 secondes, 456 cartes reprises, données inchangées.
2. **La première nuit, les pointages de plus d'un an sont supprimés définitivement** (`SCAN_RETENTION_DAYS`).
3. Un badge présenté plus de 15 minutes après le début du cours marque l'élève en retard, sauf autre réglage.
4. La borne n'accepte plus le matricule : les élèves sans carte doivent en recevoir une.
5. La notification des parents est désactivée par défaut.
