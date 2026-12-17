# Guide comptable

> V28 du 2026-12-16. Les écrans cités sont ceux du rôle Comptable (`ACCOUNTANT`), sous `/<établissement>/admin/…`. Les parcours marqués ✔ ont été joués pendant la démonstration V27, sur données fictives.

## 1. Facturer ✔

1. Ouvrez **Finances** (`finances`), puis **Nouvelle facture**.
2. Choisissez l'élève et la date d'échéance.
3. Ajoutez les lignes : frais du catalogue ou ligne libre.
4. Pour un échéancier, cochez « paiement en plusieurs fois » et choisissez le nombre d'échéances.
5. Le numéro de facture est attribué automatiquement.

*Attention :*
- *Le bouton de suppression d'une facture agit sans confirmation, mais le serveur refuse de supprimer une facture qui a déjà des paiements.*
- *Une ligne mal remplie affichait « undefined ». Le correctif #815, en cours de fusion, affiche à la place ce qui manque.*

## 2. Encaisser ✔

1. Sur la facture, choisissez **Enregistrer un paiement** : montant, mode (espèces ou virement) et date.
2. Le reste à payer se met à jour.
3. Il est impossible d'encaisser plus que le reste dû.

**Encaissement hors ligne :** il n'est **pas** permis. C'est volontaire : il n'existe pas encore de mécanisme validé contre les doubles paiements.

## 3. Reçus

- **Reçu familial** ✔ : un reçu numéroté pour un paiement couvrant les factures d'une famille, téléchargeable en PDF.
- **Reçu d'un paiement isolé :** *partiel*. Le serveur le produit, mais aucun bouton ne permet de le télécharger dans l'interface. Il affiche aussi encore « COMPLETED » et « 200,000 » au lieu de libellés et de montants en français.

## 4. Suivre

- **Impayés et situation par famille**, depuis **Finances**.
- **Exports comptables** (`accounting-exports`) : extraction des écritures.
- **Tableaux de bord** : encaissements par période.

## 5. Mobile Money

Les passerelles (CinetPay, PayTech, Wave, Orange Money) existent dans le code. Elles ne sont **pas** activées et n'ont **jamais** été essayées avec un opérateur réel : contrats opérateurs et essais en bac à sable sont à faire. Conception prévue dans le code, à valider en bac à sable : seul le serveur crédite une facture, sur notification de l'opérateur dont la signature est vérifiée, et il refuse tout dépassement du reste dû.
