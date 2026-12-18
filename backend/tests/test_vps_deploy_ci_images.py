"""deploy/vps/deploy.sh : la production télécharge les images construites par la CI au lieu de les construire.

Constat 2026-12-18 : construire sur le VPS partagé (6 cœurs) portait la charge à 36–45 et ralentissait
le site pendant ~4 min, même image par image. Les images viennent désormais de ghcr.io
(.github/workflows/publish-images.yml), étiquetées avec le SHA complet du commit déployé.
Docker, git, sudo et curl sont simulés : aucun service réel n'est touché.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
VPS = REPO_ROOT / "deploy" / "vps"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "publish-images.yml"
pytestmark = pytest.mark.skipif(not (VPS / "deploy.sh").exists(), reason="dépôt complet requis (deploy/vps)")

REV = "0123456789abcdef0123456789abcdef01234567"
REG = "ghcr.io/skaba89/gestion-scolaire-pro"


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def _run(tmp_path: Path, *, pull_ok: bool, build_local: bool = False, running_sha: str = REV[:8]):
    repo = tmp_path / "gestion-scolaire-pro"
    (repo / "deploy" / "vps" / "scripts").mkdir(parents=True)
    shutil.copy(VPS / "deploy.sh", repo / "deploy" / "vps" / "deploy.sh")
    shutil.copy(VPS / "scripts" / "attendre-calme.sh", repo / "deploy" / "vps" / "scripts" / "attendre-calme.sh")
    _stub(repo / "deploy" / "vps" / "scripts" / "images-rollback.sh", 'echo "rollback $*" >> "$LOG"\n')
    (repo / ".env.docker").write_text("VPS_DOMAIN=exemple.invalid\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _stub(bin_dir / "sudo", 'exec "$@"\n')
    _stub(bin_dir / "git", f'case "$*" in "rev-parse HEAD") echo {REV};; rev-parse*) echo {REV[:8]};; *) echo "git $*" >> "$LOG";; esac\n')
    _stub(bin_dir / "docker", '''echo "docker $*" >> "$LOG"
case "$*" in
  *"config --format json"*) echo '{"name": "gestion-scolaire-pro"}';;
  pull*) [ "$PULL_OK" = 1 ] || exit 1;;
esac
exit 0
''')
    _stub(bin_dir / "curl", f'echo \'{{"status": "healthy", "release_sha": "{running_sha}"}}\'\n')
    load = tmp_path / "loadavg"
    load.write_text("1.00 1.00 1.00 1/1 1\n")
    log = tmp_path / "calls.log"
    log.write_text("")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "LOG": str(log), "FICHIER_CHARGE": str(load),
           "PULL_OK": "1" if pull_ok else "0", "DEPLOY_BUILD_LOCAL": "1" if build_local else "0"}
    proc = subprocess.run([str(repo / "deploy" / "vps" / "deploy.sh")], env=env, capture_output=True, text=True)
    return proc, log.read_text().splitlines()


def test_deploy_uses_the_ci_images_of_the_exact_commit(tmp_path):
    proc, calls = _run(tmp_path, pull_ok=True)
    assert proc.returncode == 0, proc.stderr
    assert not [c for c in calls if " build " in f"{c} "], "aucune construction sur l'hôte"
    pulls = [f"docker pull -q {REG}-api:{REV}", f"docker pull -q {REG}-frontend:{REV}"]
    assert all(p in calls for p in pulls)
    # Images en service conservées AVANT de remplacer :latest.
    assert calls.index("rollback preserver") < calls.index(pulls[0])
    tags = [c for c in calls if c.startswith("docker tag")]
    assert tags == [
        f"docker tag {REG}-api:{REV} gestion-scolaire-pro-api:latest",
        f"docker tag {REG}-api:{REV} gestion-scolaire-pro-worker:latest",
        f"docker tag {REG}-frontend:{REV} gestion-scolaire-pro-frontend:latest",
    ]
    migrate = next(i for i, c in enumerate(calls) if "alembic upgrade head" in c)
    assert max(calls.index(t) for t in tags) < migrate
    assert f"docker rmi {REG}-api:{REV} {REG}-frontend:{REV}" in calls


def test_missing_ci_image_stops_before_touching_the_services(tmp_path):
    proc, calls = _run(tmp_path, pull_ok=False)
    assert proc.returncode == 4
    assert "introuvable" in proc.stderr and "DEPLOY_BUILD_LOCAL=1" in proc.stderr
    assert not [c for c in calls if " up " in f"{c} " or "alembic" in c or c.startswith("docker tag")]


def test_local_build_remains_available_as_a_fallback(tmp_path):
    proc, calls = _run(tmp_path, pull_ok=False, build_local=True)
    assert proc.returncode == 0, proc.stderr
    builds = [c for c in calls if " build " in f"{c} "]
    assert [b.rsplit(" ", 1)[-1] for b in builds] == ["api", "worker", "frontend"]
    assert not [c for c in calls if c.startswith("docker pull")]


def test_deploy_fails_when_another_version_answers(tmp_path):
    """P601 : l'API qui répond doit être la version demandée, sinon échec explicite (retour arrière indiqué)."""
    proc, _ = _run(tmp_path, pull_ok=True, running_sha="deadbeef")
    assert proc.returncode == 5
    assert REV[:8] in proc.stderr and "images-rollback.sh" in proc.stderr


def test_publish_workflow_builds_like_the_vps_and_tags_the_commit():
    text = WORKFLOW.read_text()
    assert "branches: [main]" in text
    assert "packages: write" in text
    assert "--build-arg VITE_API_URL=/api" in text
    assert "${{ needs.gate.outputs.sha }}" in text
    for name, dockerfile in (("api", "./backend/Dockerfile"), ("frontend", "./Dockerfile")):
        assert f"name: {name}," in text and f"dockerfile: {dockerfile}" in text


def test_publish_waits_for_a_green_ci_of_the_same_commit():
    """P601 (R16) : plus de publication à chaque push ; seulement après la CI verte du même commit."""
    text = WORKFLOW.read_text()
    on_block = text.split("\non:\n", 1)[1].split("\nconcurrency:", 1)[0]
    assert "workflow_run:" in on_block and "workflows: [CI]" in on_block
    assert "push:" not in on_block, "une publication déclenchée par push contournerait la CI"
    assert "github.event.workflow_run.conclusion == 'success'" in text
    assert "github.event.workflow_run.event == 'push'" in text
    assert "status=success" in text and "event=push" in text
    assert "needs: gate" in text
    # La version publiée est celle du run CI, jamais le dernier commit de main.
    assert "github.sha" not in text


def test_publish_attests_and_pins_actions():
    text = WORKFLOW.read_text()
    assert "--sbom=true" in text and "--provenance=mode=max" in text
    uses = [line.split("uses:", 1)[1].strip() for line in text.splitlines() if "uses:" in line]
    assert uses, "actions attendues"
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), f"action non épinglée par SHA : {ref}"
