# P0-02 · défaut local de rendu

Dans src/pages/admin/Analytics.tsx, une erreur de chargement pouvait afficher le bandeau tout en substituant 0 aux champs absents. La PR #852 conditionne les blocs à neuf nombres finis et à un chargement réussi. Un champ incomplet masque le groupe entier et permet un nouvel essai. Les zéros numériques restent admis.

Le contrat serveur reste à examiner. Dans backend/app/api/v1/endpoints/core/analytics.py vers les lignes 750–774, une absence de présences ou de notes peut donner 0. La présence utilise 30 jours et la moyenne normalise chaque note sur 20. La requête adminQueries.analyticsKPIs ne transmet pas la période sélectionnée. La tendance de présence la reçoit. Ces observations ne démontrent pas la cause du signalement OVH.

Pour chaque période et cycle autorisés, comparer effectifs, enseignants et classes aux lignes sources éligibles, puis les numérateurs et dénominateurs de présence et recouvrement. Refaire les agrégats GNF en Decimal et rapprocher factures, remises, annulations et encaissements. Distinguer dénominateur absent, zéro mesuré, calcul invalide et service indisponible. Aucune comparaison SQL réelle effectuée.
