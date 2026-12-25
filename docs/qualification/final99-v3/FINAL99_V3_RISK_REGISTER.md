# FINAL99 V3 — registre des risques (25-12-2026)

| Id | Risque | Probabilité | Impact | Mesure | Responsable |
|---|---|---|---|---|---|
| R-01 | Hôte OVH saturé par d'autres projets pendant la présentation (charge 20 sur 6 cœurs mesurée le 25-12, swap plein) | élevée | pages au-delà de 30 s | suspendre les tests des autres projets le 26-12 ; contrôler la charge avant de commencer | propriétaire |
| R-02 | IA arrêtée de nouveau par une autre opération | moyenne | réponses rédigées indisponibles | note dans le dossier privé de la DEMO ; `ia-relancer.sh` ; démonstration des réponses à règles | session GSP |
| R-03 | Blocage de connexion après plus de 5 changements de rôle par minute | moyenne | une minute perdue | une fenêtre ouverte à l'avance par rôle | présentateur |
| R-04 | Coupure du tunnel ou d'Internet | faible | présentation interrompue | partage de connexion et captures de secours | présentateur |
| R-05 | Nouvelle alerte de dépendance HIGH qui bloque la CI | moyenne (2 le 22-12) | fusions bloquées, aucun effet sur la DEMO | correction minimale, comme #878 et #883 | session GSP |
| R-06 | MFA non vérifiée sur la DEMO (V2-013) | — | bloque le GO production | clôture après le 26-12 | session GSP |
| R-07 | main non protégée sur GitHub | faible | fusion sans les 6 contrôles possible | activer la protection de branche | propriétaire |
| R-08 | Données créées pendant la présentation | faible | données de démonstration modifiées | noms manifestement fictifs ; sauvegardes de la DEMO disponibles | présentateur |
| R-09 | Performance insuffisante en production à plus de 25 utilisateurs | élevée | expérience dégradée | chantier P11 en environnement isolé | après le 26-12 |
