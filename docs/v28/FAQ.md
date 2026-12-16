# Questions fréquentes

> V28 du 2026-12-16. Les réponses s'appuient sur le code de `main`. `[À COMPLÉTER]` marque une information que la direction doit fournir.

## Généralités

**Faut-il installer quelque chose ?**
Non. Le logiciel s'ouvre dans un navigateur. Sur téléphone, on peut l'ajouter à l'écran d'accueil.

**Quels établissements sont concernés ?**
De la maternelle à l'université, ainsi que les centres de formation et les établissements multi-cycles : 9 profils.

**Dans quelles langues ?**
Français, anglais, espagnol, arabe et chinois.

## Données et sécurité

**Une autre école peut-elle voir nos données ?**
Non. L'isolation est appliquée par la base de données elle-même, pas seulement par l'interface. Elle a été vérifiée en démonstration (scénario 16).

**Où sont hébergées les données ?**
Sur un serveur OVH. `[À COMPLÉTER : pays du centre de données, contrat]`

**Sont-elles sauvegardées ?**
Oui, chaque jour, avec une copie chiffrée hors du serveur.

**Sont-elles chiffrées ?**
Les échanges passent en HTTPS et les sauvegardes hors site sont chiffrées. Les données ne sont **pas** chiffrées au niveau de l'application dans la base. La politique de confidentialité affirme le contraire et doit être corrigée (voir [CONFORMITE_ET_APPROBATIONS.md](CONFORMITE_ET_APPROBATIONS.md)).

**Pouvons-nous récupérer nos données ?**
Un export des données personnelles existe. Les conditions de réversibilité en fin de contrat restent à rédiger.

## Usage

**Que se passe-t-il sans Internet ?**
L'enseignant peut faire l'appel : il part au retour du réseau, sans doublon. Les autres écrans affichent « Cette page nécessite une connexion ». Encaisser hors ligne est volontairement interdit.

**Peut-on payer par Mobile Money ?**
Pas encore. Le code des passerelles existe, mais l'activation attend les contrats opérateurs et des essais.

**Les parents reçoivent-ils des SMS ?**
Les canaux SMS, WhatsApp, push et e-mail sont prévus. Ils demandent des comptes chez des prestataires. Les relances automatiques sont désactivées par défaut.

**L'IA est-elle obligatoire ?**
Non, tout fonctionne sans elle. Elle n'est pas encore ouverte sur des données réelles d'élèves.

## Offres

**Combien ça coûte ?**
- Standard : 49,99 €/mois, jusqu'à 500 élèves.
- Medium : 99,99 €/mois, de 501 à 999 élèves.
- Premium : 499,99 €/mois, à partir de 1 000 élèves.
- Entreprise : sur devis.

L'année se paie au prix de 10 mois. Le paiement se fait en GNF.

**Y a-t-il un essai ?**
Oui, 30 jours. Il n'y a pas d'offre gratuite.

**Toutes les fonctions sont-elles dans toutes les offres ?**
Oui. Seules les limites changent : élèves, utilisateurs, stockage, requêtes IA.

## Support

**Qui contacter ?**
`[À COMPLÉTER : adresse, téléphone, horaires]`
