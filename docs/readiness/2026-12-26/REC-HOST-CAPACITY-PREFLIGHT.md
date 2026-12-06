# REC — prévol de capacité du serveur, lecture seule

Le script `scripts/readiness/check_rec_host_capacity.py` mesure réellement
la place disponible sur un point de montage et la mémoire disponible depuis
`/proc/meminfo`, sur **le serveur Linux sur lequel il est exécuté**.

```bash
python3 scripts/readiness/check_rec_host_capacity.py --mount /
```

Aucun accès Docker, GitHub, API, réseau, variable d'environnement, secret ou
base de données. Le script ne modifie aucun fichier. Les seuils de prévol sont
5 Gio de disque libre et 1 Gio de RAM disponible (valeurs minimales
conservatrices pour précontrôle, **pas** un dimensionnement REC ou production).

Codes : 0 = CAPACITY_PRECHECK_PASS, 1 = BLOCKED, 2 = INVALID.
Le succès signifie seulement que les deux seuils instantanés ont été atteints.
Il ne constitue ni une preuve de performance, ni un GO_DEMO, ni une
autorisation de déploiement. L'exécution sur le VPS de production ne validerait
pas un environnement REC : identifier l'hôte avant utilisation.
