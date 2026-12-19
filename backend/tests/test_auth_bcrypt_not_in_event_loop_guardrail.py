"""Garde-fou P606 L2 : aucun calcul bcrypt direct dans un endpoint `async def`.

`verify_password` / `get_password_hash` coûtent des centaines de millisecondes
de CPU. Appelés directement dans un `async def`, ils figent la boucle
d'événements, donc toutes les requêtes du processus. Ils doivent passer par
`await run_in_threadpool(verify_password, ...)` (une simple référence passée en
argument, pas un appel). La connexion a été corrigée par #841 ; ce garde-fou
couvre tous les endpoints d'authentification (changement et réinitialisation
du mot de passe, inscription, diagnostic) et empêche le retour du défaut.
"""
import ast
from pathlib import Path

AUTH = Path(__file__).resolve().parents[1] / "app" / "api" / "v1" / "endpoints" / "core" / "auth.py"
BCRYPT_FUNCTIONS = {"verify_password", "get_password_hash"}


def _direct_bcrypt_calls_in_async_functions(source: str) -> list[str]:
    offenders: list[str] = []
    for func in ast.walk(ast.parse(source)):
        if not isinstance(func, ast.AsyncFunctionDef):
            continue
        for node in ast.walk(func):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in BCRYPT_FUNCTIONS
            ):
                offenders.append(f"{func.name}:{node.lineno} {node.func.id}()")
    return offenders


def test_no_direct_bcrypt_call_in_async_auth_endpoints():
    offenders = _direct_bcrypt_calls_in_async_functions(AUTH.read_text(encoding="utf-8"))
    assert offenders == [], (
        "bcrypt appelé directement dans un endpoint async (boucle d'événements figée) : "
        + ", ".join(offenders)
        + " — utiliser await run_in_threadpool(fonction, ...)"
    )


def test_guardrail_detects_a_direct_call():
    """Le garde-fou lui-même : un appel direct est bien détecté, un passage
    en référence à run_in_threadpool ne l'est pas."""
    bad = "async def f(p, h):\n    return verify_password(p, h)\n"
    good = "async def f(p, h):\n    return await run_in_threadpool(verify_password, p, h)\n"
    assert _direct_bcrypt_calls_in_async_functions(bad) == ["f:2 verify_password()"]
    assert _direct_bcrypt_calls_in_async_functions(good) == []
