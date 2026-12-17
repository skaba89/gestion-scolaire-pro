# V28 — Documentation commerciale et conformité (FINAL99 phase 3)

Rédigée le 2026-12-16 à partir du code de `main` et des résultats de la démonstration V27 (18 scénarios, données fictives, navigateur émulé).

**Statut : brouillon à relire et à valider par des personnes habilitées.** Aucun de ces documents ne vaut validation juridique, certification ni attestation. Les zones `[À COMPLÉTER]` attendent des informations humaines, listées dans [CONFORMITE_ET_APPROBATIONS.md](CONFORMITE_ET_APPROBATIONS.md).

| # | Livrable demandé | Document | Public |
|---:|---|---|---|
| 1 | Catalogue produit premium | [CATALOGUE_PRODUIT.md](CATALOGUE_PRODUIT.md) | Commercial, client |
| 2 | Fiche commerciale | [FICHE_COMMERCIALE.md](FICHE_COMMERCIALE.md) | Client (1 page) |
| 3 | Guide administrateur | [GUIDE_ADMINISTRATEUR.md](GUIDE_ADMINISTRATEUR.md) | Établissement |
| 4 | Guide enseignant | [GUIDE_ENSEIGNANT.md](GUIDE_ENSEIGNANT.md) | Établissement |
| 5 | Guide parent | [GUIDE_PARENT.md](GUIDE_PARENT.md) | Familles |
| 6 | Guide étudiant | [GUIDE_ETUDIANT.md](GUIDE_ETUDIANT.md) | Élèves et étudiants |
| 7 | Guide comptable | [GUIDE_COMPTABLE.md](GUIDE_COMPTABLE.md) | Établissement |
| 8 | Guide d'installation | [GUIDE_INSTALLATION.md](GUIDE_INSTALLATION.md) | Exploitation |
| 9 | Guide d'exploitation | [GUIDE_EXPLOITATION.md](GUIDE_EXPLOITATION.md) | Exploitation |
| 10 | Documentation API | [API_REFERENCE.md](API_REFERENCE.md) (générée : 731 opérations) | Intégrateurs |
| 11 | FAQ | [FAQ.md](FAQ.md) | Tous |
| 12 | Argumentaire commercial | [ARGUMENTAIRE_COMMERCIAL.md](ARGUMENTAIRE_COMMERCIAL.md) | Équipe commerciale (interne) |
| 13 | Présentation de 10 minutes | [PRESENTATION_10_MIN.md](PRESENTATION_10_MIN.md) | Directeur ou promoteur |
| 14 | Présentation de 30 minutes | [PRESENTATION_30_MIN.md](PRESENTATION_30_MIN.md) | Équipe de direction |
| 15 | Présentation institutionnelle | [PRESENTATION_INSTITUTIONNELLE.md](PRESENTATION_INSTITUTIONNELLE.md) | Ministère, partenaires |
| — | Mentions légales, confidentialité, approbations manquantes | [CONFORMITE_ET_APPROBATIONS.md](CONFORMITE_ET_APPROBATIONS.md) | Direction, juriste |

## Constats principaux

1. **La politique de confidentialité publiée était inexacte.** Elle annonçait un chiffrement AES-256 des données de santé et des IBAN qui n'existe pas, et une catégorie « santé » absente du modèle de données. Corrigée en V28 (lot P403) : elle décrit désormais le chiffrement en transit, les sauvegardes chiffrées et le cloisonnement RLS ; un test vitest empêche le retour de ces mentions. Validation juridique à faire.
2. **Il n'existe pas de page de mentions légales.** L'identité de l'éditeur est absente des CGU.
3. **L'IA reste limitée aux données fictives** tant que la DPIA n'est pas validée. Le serveur l'impose en mode `dsig_only` ; en mode `external` (défaut du code), cette garde n'existe pas et la limitation dépend de la configuration de l'exploitant.
4. **Les paiements Mobile Money et les envois réels** (SMS, WhatsApp) ne sont pas qualifiés : aucun appel réel n'a été fait. Mobile Money est présenté partout comme « non disponible ».
5. **La documentation API publique** contient un ancien domaine de contact.
6. **Capacité et appareils :** charge non qualifiée (dernières mesures de recette : p95 ≈ 1 s à 50 utilisateurs simultanés, dégradation à 100) ; appel hors ligne démontré seulement en navigateur émulé.

## Règles d'écriture suivies

- Chaque fonction est présentée avec son état réel : démontrée en V27, code présent, partielle ou non disponible.
- Aucun chiffre de charge, aucune certification, aucun engagement juridique, aucun client ni témoignage n'a été inventé.
- Toute affirmation technique renvoie au code ou à une preuve ; sinon elle est marquée « prévu », « à valider » ou « non disponible » (relecture P403 du 2026-12-17).
- Les guides renvoient aux procédures existantes, comme `deploy/vps/README.md`, au lieu de les recopier.

## Mises à jour à prévoir

- Après la fusion de #812 à #815 : retirer les mentions « en cours de fusion ».
- Au gel de la version candidate (V29) : regénérer `API_REFERENCE.md` sur le commit gelé.
- Captures d'écran : celles de V27 restent hors du dépôt (`~/gsp-demo/captures/v27/`). Les intégrer après relecture, sur données fictives seulement.
