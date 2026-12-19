"""P606 L2 — la vérification bcrypt de /auth/login/ ne tourne pas dans la boucle d'événements.

`login` est un `async def` : tout calcul synchrone qui y est exécuté directement
fige le processus (toutes les requêtes en cours) pendant sa durée. bcrypt
coûte des centaines de millisecondes par appel ; au pic de connexion du matin,
chaque tentative bloquait donc tout le worker uvicorn
(docs/final99/phase5/annexes/A2_P506_P507_PERFORMANCE_EXPORTS.md, E15).

La sonde remplace `verify_password` dans le module de l'endpoint et note si une
boucle asyncio tourne dans le fil qui l'exécute : dans la boucle → défaut ; dans
le pool de threads → correct. Les deux appels sont couverts : le hachage factice
(compte inconnu, anti-énumération) et la vérification réelle.
"""
import asyncio
import os

os.environ.setdefault("BOOTSTRAP_SECRET", "test-bootstrap-secret-key-for-ci-32chars")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-pytest-only-32chars")

import pytest
from conftest import get_test_client

client = get_test_client()

BOOTSTRAP_URL = "/api/v1/auth/bootstrap/"
LOGIN_URL = "/api/v1/auth/login/"
STRONG_PASSWORD = "BcryptOffLoop!2026"


@pytest.fixture(scope="module", autouse=True)
def _setup():
    from app.core.database import Base, engine
    from app.api.v1.endpoints.core.auth import limiter as auth_limiter
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    previous = auth_limiter.enabled
    auth_limiter.enabled = False  # le limiteur par IP n'est pas l'objet de ce test
    yield
    auth_limiter.enabled = previous


@pytest.fixture
def probe(monkeypatch):
    """Remplace verify_password par une sonde qui délègue au vrai calcul."""
    import app.api.v1.endpoints.core.auth as auth_module

    real_verify = auth_module.verify_password
    calls: list[bool] = []

    def _probe(plain, hashed):
        try:
            asyncio.get_running_loop()
            calls.append(True)  # exécuté dans la boucle d'événements
        except RuntimeError:
            calls.append(False)  # exécuté hors boucle (pool de threads)
        return real_verify(plain, hashed)

    monkeypatch.setattr(auth_module, "verify_password", _probe)
    return calls


def _fresh_super_admin() -> str:
    from app.core.database import SessionLocal
    from sqlalchemy import text

    db = SessionLocal()
    try:
        ids = [r[0] for r in db.execute(text("SELECT user_id FROM user_roles WHERE role = 'SUPER_ADMIN'")).fetchall()]
        db.execute(text("DELETE FROM user_roles WHERE role = 'SUPER_ADMIN'"))
        for uid in ids:
            db.execute(text("DELETE FROM users WHERE id = :id"), {"id": uid})
        db.commit()
    finally:
        db.close()

    resp = client.post(
        BOOTSTRAP_URL,
        json={"bootstrap_key": os.environ["BOOTSTRAP_SECRET"], "new_password": STRONG_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["credentials"]["email"]


class TestLoginBcryptOffEventLoop:
    def test_unknown_account_dummy_hash_runs_off_the_event_loop(self, probe):
        resp = client.post(LOGIN_URL, data={"username": "inconnu-p606@example.invalid", "password": "x"})
        assert resp.status_code == 401, resp.text
        assert probe, "verify_password n'a pas été appelé (hachage factice anti-énumération)"
        assert not any(probe), "bcrypt exécuté dans la boucle d'événements (compte inconnu)"

    def test_real_password_check_runs_off_the_event_loop(self, probe):
        email = _fresh_super_admin()
        resp = client.post(LOGIN_URL, data={"username": email, "password": "mauvais-mot-de-passe"})
        assert resp.status_code == 401, resp.text
        assert probe, "verify_password n'a pas été appelé"
        assert not any(probe), "bcrypt exécuté dans la boucle d'événements (compte existant)"

    def test_correct_password_still_logs_in(self, probe):
        """Non-régression fonctionnelle : le bon mot de passe ouvre toujours la session."""
        email = _fresh_super_admin()
        resp = client.post(LOGIN_URL, data={"username": email, "password": STRONG_PASSWORD})
        assert resp.status_code == 200, resp.text
        assert probe and not any(probe)
