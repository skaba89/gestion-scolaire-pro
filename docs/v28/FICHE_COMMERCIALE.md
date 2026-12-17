# Fiche commerciale (1 page)

> Brouillon V28 du 2026-12-16, à valider par la direction commerciale. Les zones `[À COMPLÉTER]` attendent une information humaine.

## Gestion Scolaire Pro : la gestion de votre établissement, en ligne et en français

**Pour qui ?** Écoles maternelles et primaires, collèges, lycées, universités, centres de formation, de Conakry à l'intérieur du pays.

**Ce qui change au quotidien**
- **Inscriptions et classes :** dossiers des élèves, affectation par classe, années et périodes.
- **Appel même sans réseau :** l'enseignant fait l'appel hors connexion ; les saisies partent automatiquement au retour du réseau. *(Démontré dans un navigateur émulé ; essais sur téléphones et tablettes réels à faire.)*
- **Notes et bulletins :** saisie par évaluation, moyennes calculées, bulletins en PDF.
- **Frais de scolarité :** factures, échéanciers, encaissements (espèces, virement), reçus familiaux, suivi des impayés. *Mobile Money : pas encore disponible.*
- **Parents informés :** un portail pour suivre les notes, les absences et les factures de leurs enfants, et des annonces ciblées par classe.
- **Direction éclairée :** tableaux de bord de l'établissement et, pour un groupe scolaire, vue de tous les établissements.

**Pourquoi nous faire confiance ?**
- **Données isolées :** chaque établissement est séparé des autres jusque dans la base de données (Row-Level Security PostgreSQL).
- **Accès sécurisés :** droits par rôle (direction, secrétariat, comptabilité, enseignant, parent, élève…) et double authentification.
- **Données protégées :** connexions chiffrées (HTTPS), sauvegardes quotidiennes, dont une copie chiffrée hors du serveur.
- **Langues :** français, anglais, arabe, espagnol, chinois.
- **IA facultative :** l'assistance IA est optionnelle et les fonctions scolaires n'en dépendent pas. Elle n'est pas ouverte sur des données réelles d'élèves.

**Tarifs** (en euros, payables en GNF par virement ; 30 jours d'essai ; TVA et taux de change à confirmer `[À COMPLÉTER]`)

| Standard ≤ 500 élèves | Medium 501–999 | Premium ≥ 1 000 | Entreprise (plusieurs établissements) |
|---|---|---|---|
| 49,99 €/mois | 99,99 €/mois | 499,99 €/mois | sur devis |

**Contact :** `[À COMPLÉTER : nom, téléphone, e-mail, adresse de l'éditeur]`

---

### Notes internes pour l'équipe commerciale (à ne pas imprimer)

- Ne pas promettre les paiements Mobile Money, les SMS ou WhatsApp réels, ni l'IA sur données réelles. Voir [CATALOGUE_PRODUIT.md](CATALOGUE_PRODUIT.md), section « Ce que le catalogue ne promet pas ».
- Ne pas annoncer de chiffrement des données en base (AES ou autre) ni de « données de santé » : ni l'un ni l'autre n'existe. La politique de confidentialité a été corrigée en ce sens (V28) ; sa validation juridique reste à faire ([CONFORMITE_ET_APPROBATIONS.md](CONFORMITE_ET_APPROBATIONS.md)).
- Ne pas annoncer de nombre d'utilisateurs simultanés tant que la charge n'est pas qualifiée. Dernières mesures de recette (non qualifiées, hors production) : p95 d'environ 1 s à 50 utilisateurs simultanés, dégradation nette à 100. Aucune capacité n'est garantie.
- Ne citer aucun client, témoignage ni chiffre d'adoption : aucun n'est vérifiable à ce jour.
