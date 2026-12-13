"""Réglage du ramasse-miettes pour un processus API de longue durée (PERF-GC-01).

Constat (REC, 2026-12-13) : après l'import de l'application, environ 344 000 objets
Python vivent jusqu'à l'arrêt du processus (routes, schémas Pydantic, modèles ORM).
Chaque collecte complète les reparcourait tous : 180 à 240 ms pendant lesquelles le
worker ne traite aucune requête, déclenchées de préférence par les requêtes qui
allouent beaucoup (listes, exports).

``gc.freeze()`` sort ces objets du périmètre des collectes. Le ramasse-miettes reste
actif : tout objet créé ensuite, donc par les requêtes, est collecté normalement.
"""
import gc
import logging

logger = logging.getLogger(__name__)


def freeze_startup_heap() -> int:
    """À appeler une fois, à la fin du démarrage. Renvoie le nombre d'objets figés."""
    gc.collect()  # ne pas figer les déchets du démarrage
    gc.freeze()
    frozen = gc.get_freeze_count()
    logger.info("GC: %d objets de démarrage exclus des collectes", frozen)
    return frozen


def unfreeze_startup_heap() -> None:
    """Symétrique, à l'arrêt : un processus qui redémarre l'application (tests) ne cumule rien."""
    gc.unfreeze()
