# DSIG AI Performance V1 – candidat P05/P06

Date : 19 décembre 2026. Base : `54b0581` (streaming DSIG #850).
P05/P06 : règles déterministes **sans données réelles**. Aucun déploiement.

## Contrat et exemple de recette

Utiliser l'assistant existant sous un compte du personnel autorisé. Le contrat
`POST /api/v1/ai/chat` reste inchangé pour V1/V2, JSON ou SSE.

Dans l'environnement déclaré synthétique (`DSIG_AI_SYNTHETIC_DATA=1`), un
compte autorisé à lire les frais ou les paiements (`fees:read` ou
`payments:read` dans la matrice existante) peut envoyer :

```text
simulation frais=1500000 GNF; remise=0 GNF; payé=950000 GNF
```

Résultat calculé sans LLM : **550 000 GNF**. Autres cas :
- frais 2 500 000, remise 0, payé 1 750 000 → 750 000 GNF ;
- frais 1 500 000, remise 100 000, payé 950 000 → 450 000 GNF ;
- montant payé supérieur au net → reste 0 et trop-perçu explicite.

Pas de précision monétaire ambiguë, d'arrondi ou de float : GNF entier,
12 chiffres maximum, Decimal, remise non supérieure aux frais. Une commande
invalide, une autre devise, un identifiant ou un suffixe sont refusés ; rien
n'est envoyé au fournisseur. Les montants ne sont ni stockés ni associés à
une personne. Ce n'est pas un calcul comptable sur les factures de GSP.
Le garde synthétique reste celui de l'environnement existant ; il ne valide
pas le caractère réellement fictif d'une donnée. **N'utiliser que des
montants fictifs.**

## Local FAQ / navigation

Questions reconnues par liste étroite de phrases normalisées :
- Comment ajouter un étudiant/élève ? (portail admin et droits lecture/écriture)
- Voir les notes (permission `grades:read` et portail approprié)
- Voir les absences du jour (permission `attendance:read`)
- Voir les paiements/frais (permission `fees:read` du menu Finances)
- Contacter l'administration (coordonnées officielles, jamais inventées)

Les réponses ne sont ni liens ni accès à une ressource. Elles se limitent à
des menus existants, **s'ils sont visibles** dans le portail. Les contrôles
des API, modules, cycle et tenant restent inchangés. Aucun accès aux tables,
aucune permission ajoutée, aucun calcul sur une donnée récupérée côté client.

Les formulations financières ambiguës et les demandes statistiques scolaires
détectées ne reçoivent pas de chiffre inventé : renvoi à une source autorisée.
Les autres questions (p. ex. « Combien de planètes dans le système solaire ? »)
conservent le fournisseur préexistant. Les règles ne constituent pas une
détection sémantique exhaustive des demandes mal formulées : **pas de garantie
universelle d'absence d'hallucination du LLM pour les requêtes inconnues**.

La réponse JSON locale est identifiable par `model=dsig-business-rules`,
usage LLM nul. En SSE V2, un seul delta local immédiat puis done indiquant le
même modèle ; en V1, format texte historique et [DONE]. Il ne s'agit pas de
simuler du streaming génératif : la règle est déjà résolue.

## Sécurité/rollback

La voie locale est exécutée après l'authentification, les restrictions de
rôle, abonnement, taille des messages et débit déjà appliqués par la route.
Pas de données scolaires, d'identifiants, de secrets ni de nouveaux accès
RAG. Aucun cache contenant des entrées utilisateur, aucune persistance, aucune
migration, aucun changement de permissions, de configuration ou de réseau.
Le mode synthétique ne constitue pas un contrôle DPIA ; aucun déploiement
production n'est autorisé. Pour revenir en arrière, retirer/revert le seul
candidat P05/P06 avant promotion : ni tables ni volumes affectés.

## Preuves et limites

Exécution locale ciblée : **125 tests réussis, 3 avertissements de dépendances**.
Les tests unitaires locaux prouvent le calcul exact ; les tests de route
utilisent la matrice de permissions réelle et un faux fournisseur afin
d'assertir l'absence d'appel. Vérifier également la suite existante IA
(connecteur, stream, quotas, rôles, nom établissement côté serveur).
Il ne s'agit pas d'une qualification OVH/Contabo ou PostgreSQL/RLS réelle.

P05 calcul de simulation et P06 FAQ ciblée : candidat testé, **NO-GO
production sans CI et qualification DEMO**. La consultation des soldes réels,
la recherche RAG, le cache métier tenant/ACL et les rapports complexes
asynchrones restent hors périmètre et non qualifiés.
