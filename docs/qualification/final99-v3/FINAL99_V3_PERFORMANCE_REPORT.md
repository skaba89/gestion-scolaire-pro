# FINAL99 V3 — rapport performance (25-12-2026)

- **Hôte OVH partagé** : 6 cœurs, 11,4 Gio de mémoire. Le 25-12 : swap plein (4 Gio sur 4), de 1,4 à 4,2 Gio disponibles selon le moment.
- **Charge moyenne** : elle oscille entre 7 et 20, sous l'effet des tests en boucle d'un autre projet sur le même hôte.
- **Effet mesuré** : sous charge 20, la page Appel de l’enseignant a dépassé 30 s une fois. La mesure hors saturation n’a pas pu être faite : la charge est montée à 56 à 07:44 UTC (vérification de types et tests d’un autre projet, swap plein). Ce constat confirme R-01.
- **IA** : modèle de 1,6 Go résident. Premier octet en 10 s.
- **Charge applicative** : pas de nouveau test de montée en charge. Le dernier constat (dégradation dès 25 utilisateurs) reste valable. P11 doit être exécuté dans un environnement isolé, jamais sur l'hôte partagé.
