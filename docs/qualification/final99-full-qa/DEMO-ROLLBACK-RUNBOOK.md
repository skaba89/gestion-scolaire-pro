# Retour arrière de la DEMO

Déclencheurs : santé KO, régression de recette, écart d'image, demande du propriétaire.

1. Remettre l'étiquette précédente (conservée) : `./dc.sh up -d --no-deps api worker frontend`.
2. Si des données ont été modifiées par la version promue : restaurer le `pg_dump` pris à
   l'étape B de la promotion dans la base DEMO (arrêt API/worker pendant la restauration),
   puis les objets MinIO depuis la copie sha256.
3. Vérifier : digests démarrés = étiquette précédente, `verif.sh` OK, agrégats identiques à ceux
   relevés avant la promotion.
4. Rouvrir les anomalies concernées (REOPENED) et consigner l'incident dans QA-RELEASE-HISTORY.md.

Exercices mesurés le 2026-12-21 sur le candidat isolé (copie des données DEMO) :
- retour d'image c85848a5 → rc6-da6f78b4 : coupure 12,9 s ; retour au candidat : 12,6 s ;
  image démarrée vérifiée par digest (sha256:2ff11e1b…) ;
- restauration complète de la base en 7,2 s (9 agrégats identiques) et des objets en 3,3 s
  (1 objet, même clé, empreinte sha256 identique).
Le retour d'image n'a pas encore été exercé sur la DEMO elle-même : il le sera à la première
promotion autorisée.
