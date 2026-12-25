# Jour J — plan de secours

| Incident | Signe | Action immédiate | Ce qu'on dit et ce qu'on montre ensuite |
|---|---|---|---|
| L'IA ne répond pas avec le modèle | « Le service IA local est indisponible » | Relancer l'IA avec `ia-relancer.sh` (dossier privé de la DEMO), puis réessayer au bout d'une minute | Montrer la simulation de reste à payer et l'aide à la navigation, qui ne dépendent pas du modèle ; montrer ensuite les captures de réponses du modèle prises en répétition |
| Connexion refusée après plusieurs changements de rôle | « Trop de tentatives » ou retour à la page de connexion | Attendre 60 secondes ; passer à une fenêtre déjà connectée | Utiliser les fenêtres ouvertes à l'avance, une par rôle |
| Tunnel ou Internet coupé | La page ne charge plus | Rouvrir le tunnel ; sinon, partage de connexion depuis un téléphone | Dérouler la présentation sur les captures d'écran de répétition (un dossier par rôle) |
| Page lente | Plus de 5 secondes | Ne pas recharger plusieurs fois ; passer à l'étape suivante et revenir plus tard | Vérifier qu'aucune autre tâche lourde ne tourne sur le serveur |
| Erreur inattendue sur une page | Message d'erreur | Passer à l'étape suivante, noter l'URL et l'heure | La page est reprise après la présentation, sur la base de l'anomalie notée |
| Service de la DEMO arrêté | Erreur 502 ou page blanche | Lancer `verif-jour-j.sh` pour identifier le service en cause | Ne jamais réinitialiser la base de la DEMO ni relancer un jeu de données avec réinitialisation |

## Préparer la veille

- Vérifier que `verif-jour-j.sh` affiche `PRÊT`.
- Prendre une capture d'écran de chaque étape du déroulé, en particulier une réponse du modèle IA. Les ranger dans le dossier privé de la DEMO, jamais dans ce dépôt public.
- Avoir un deuxième accès Internet prêt (téléphone).
