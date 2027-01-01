# Export comptable (GSP vers Kora)

Éteint par défaut : `ACCOUNTING_EXPORT_ENABLED=false`.

**Principe.** Un lot contient les encaissements et les annulations présents en base, moins ceux déjà exportés
(`backend/app/services/accounting_export.py`). Le code des paiements n'est pas modifié : aucun chemin
d'encaissement ne peut être oublié et une panne de l'export ne bloque pas la caisse.

**Parcours.** Renseigner les comptes et la date de départ → préparer un lot → le faire approuver par une autre
personne → télécharger le CSV → l'importer dans Kora, où il crée des brouillons à valider par le comptable.

**Règles**
- Totaux par jour, sens et mode de paiement. Aucun élève, aucune référence, aucun numéro de facture.
- Un paiement annulé donne deux mouvements, chacun à sa date.
- Un mouvement n'entre que dans un lot (contrainte unique en base). Une saisie tardive part au lot suivant.
- Un montant avec centimes, une autre devise ou l'annulation d'un paiement antérieur au départ sont écartés et affichés.
- Un lot approuvé est figé ; un lot préparé peut être annulé et ses mouvements redeviennent exportables.
- Un paiement modifié après son export est signalé, jamais corrigé automatiquement.

**Qui.** `payments:write` : administrateur de l'établissement et comptable. La direction n'a qu'un accès en lecture
aux finances : elle ne peut pas approuver. Une école avec un seul comptable a donc besoin de son administrateur.

**Limites.** Pas de factures, pas de total par type de frais (GSP n'enregistre pas cette information), pas d'envoi
automatique. GSP ne sait pas si le fichier a été importé. Les comptes doivent être fixés par un comptable.

**Retour arrière.** Éteindre l'option. Ne pas supprimer les tables `accounting_batches` et
`accounting_batch_lines` après un export réel : elles prouvent ce qui a été transmis.
