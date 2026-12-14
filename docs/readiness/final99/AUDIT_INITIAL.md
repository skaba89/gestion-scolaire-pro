# FINAL99 — audit initial

Référence : `main` `99fec013`, 14 décembre 2026. Production : `42cd75e9`, non modifiée.

## 1. Ce qui a changé depuis le constat fourni

| Constat fourni | Vérifié le 14 décembre |
|---|---|
| #765, CI en cours | 6 contrôles sur 6 réussis |
| #759, CI en cours | 6 sur 6 réussis ; relecture humaine de la migration attendue |
| #764, CI en échec | document seul ; échec du parcours 23, instable, corrigé par #765 |
| Maturité 85/100 | **non démontrée** ; 68/100 avec la grille FINAL99 (section 5) |

## 2. Mesures

| Élément | Valeur |
|---|---|
| Tables avec `tenant_id` et RLS forcée | 131 sur 131 (schéma de `main`, base neuve) |
| Fonctions de test serveur | 3 693, avant multiplication par les paramètres |
| Parcours E2E | 38 fichiers |
| Fichiers de test écran | 192 |
| Marqueurs TODO ou FIXME réels | 2 |

## 3. Défauts trouvés

| Défaut | Gravité | Traitement |
|---|---|---|
| Encaissement par chèque : erreur 500 | haute | #769 |
| Indicateurs financiers : factures annulées comptées, versements partiels oubliés | haute | #770 |
| Relance groupée toujours grisée, factures partielles jamais relancées | haute | #766 |
| Présences d'un enseignant : 12 000 lignes lues pour en afficher 50 | moyenne | #771 (124 ms → 8 à 14 ms en SQL) |
| Fiche de classe : emploi du temps « bientôt disponible » alors qu'il existe | moyenne | #772 |
| Neuf liens morts sur l'accueil public ; blocs de données inventées, inutilisés | moyenne | #772 |
| **Montants stockés en nombres flottants** (`invoices`, `payments`, `fees`, `payment_schedules`, `payslips`, `orders`) | haute | plan de migration à approuver |
| Mentions légales absentes du site public | haute avant présentation | contenu à fournir par DSIG |

**Nombres flottants.** Les montants entiers en GNF restent exacts. Le risque porte sur les centimes d'autres devises et sur
les comparaisons de soldes. La correction (`NUMERIC`) réécrit les tables financières : sauvegarde, répétition en recette
et accord explicite sont nécessaires.

**Exports CSV.** Les exports de données du serveur et du navigateur neutralisent les formules. Les trois sans protection
sont des modèles d'import au contenu fixe.

**IA.** La passerelle DSIG n'accepte que des données fictives, par un verrou de configuration, tant que l'analyse d'impact
sur les données personnelles n'est pas approuvée. Un délai maximal et un quota existent ; aucun coupe-circuit n'a été trouvé.

## 4. Risques pour le 26 décembre

| Risque | Conséquence | Action |
|---|---|---|
| p95 au-dessus de 1 000 ms dès 25 utilisateurs sur les exports | NO-GO performance | #759 et #771, puis campagne sur hôte calme |
| Serveur partagé avec d'autres produits | mesures non concluantes, risque pour la production | hôte dédié à la charge ; suites lourdes réservées à la CI |
| Parcours 23 instable | CI rouge sans défaut réel | fusionner #765 en premier |
| Aucun opérateur Mobile Money testé en bac à sable | paiement en ligne non qualifié | comptes marchands à fournir |
| Environnement de démonstration non qualifié | présentation fragile | à construire avant le gel du 23 décembre |
| Aucune relecture indépendante | portail P0/P1 en NO-GO | désigner une personne |

## 5. Score initial : 68/100

Estimation argumentée, non certifiée. Aucun point pour une fonctionnalité seulement documentée.

| Domaine | Score | Max | Ce qui manque |
|---|---:|---:|---|
| Architecture et maintenabilité | 6 | 8 | tables créées hors modèles, deux mécanismes hors connexion |
| Fonctionnalités | 9,5 | 12 | RH, indicateurs de risque et domaines propres non qualifiés |
| Finance | 6,5 | 10 | flottants, opérateurs réels non testés, défauts de la section 3 |
| Sécurité et isolation | 12 | 15 | revue indépendante |
| Données | 7 | 10 | autres requêtes lentes à mesurer |
| Performances | 4 | 10 | objectif non atteint à 25 utilisateurs |
| UI/UX et accessibilité | 7 | 10 | audit complet et six largeurs d'écran |
| Mobile et hors connexion | 2,5 | 5 | appareils réels, consultation hors connexion |
| IA | 2 | 5 | passerelle non qualifiée avec l'application |
| Tests et CI/CD | 6,5 | 8 | parcours instable, scan d'images non bloquant au dernier audit |
| Résilience | 3,5 | 5 | restauration à rejouer sur la version candidate |
| Documentation et commerce | 1,5 | 2 | supports de présentation |
| **Total** | **68** | **100** | |

Pour mémoire, 68/100 était aussi le score du 4 décembre, avec une autre grille : les deux ne se comparent pas.

## 6. Verdict provisoire

| Périmètre | Verdict | Raison principale |
|---|---|---|
| Développement | GO | — |
| Recette | GO fonctionnel | NO-GO performance au-delà de 10 utilisateurs |
| Démonstration | NO-GO provisoire | environnement et répétition à qualifier |
| Pilote client | NO-GO provisoire | revue indépendante, mentions légales |
| Nouvelle mise en production | en attente | accord explicite |
| Grande échelle | NO-GO | charge et opérateurs de paiement |
