"""Archive des fichiers déposés : aller-retour fidèle, refus d'une archive abîmée, aucun écrasement."""
import io
from types import SimpleNamespace

import pytest

from scripts.documents_archive import export, read_manifest, restore


class Store:
    """Stockage en mémoire, avec la partie de l'API Minio utilisée."""

    def __init__(self, **files):
        self.files = {name: (data, "image/png") for name, data in files.items()}

    def bucket_exists(self, bucket_name):
        return True

    def list_objects(self, bucket_name, recursive):
        return [SimpleNamespace(object_name=name) for name in list(self.files)]

    def get_object(self, bucket_name, object_name):
        data, kind = self.files[object_name]
        body = io.BytesIO(data)
        return SimpleNamespace(read=body.read, headers={"content-type": kind}, close=lambda: None, release_conn=lambda: None)

    def put_object(self, bucket_name, object_name, data, length, content_type):
        self.files[object_name] = (data.read(), content_type)


@pytest.fixture
def source():
    store = Store()
    store.files = {"ecole-a/photos/élève 1.png": (b"\x89PNG" * 900_000, "image/png"), "ecole-b/vide.txt": (b"", "text/plain"),
                   "ecole-b/../note.pdf": (b"%PDF", "application/pdf")}
    return store


def archive(tmp_path, store):
    path = tmp_path / "documents.tar"
    with open(path, "wb") as out:
        assert export(store, "b", out) == len(store.files)
    return path


def test_round_trip_keeps_names_types_and_content(source, tmp_path):
    target = Store()
    assert restore(target, "b", archive(tmp_path, source)) == (3, 0)
    assert target.files == source.files


def test_an_empty_store_still_gives_a_valid_archive(tmp_path):
    assert read_manifest(archive(tmp_path, Store())) == {}


@pytest.mark.parametrize("damage", ["tronquée", "altérée", "vide"])
def test_a_damaged_archive_is_refused_before_any_write(source, tmp_path, damage):
    path, target = archive(tmp_path, source), Store()
    data = path.read_bytes()
    path.write_bytes({"tronquée": data[: len(data) // 2], "altérée": data.replace(b"%PDF", b"%PDX"), "vide": b""}[damage])
    with pytest.raises(ValueError):
        restore(target, "b", path)
    assert target.files == {}


def test_existing_files_are_never_overwritten(source, tmp_path):
    path, target = archive(tmp_path, source), Store(**{"ecole-b/vide.txt": b"plus recent"})
    with pytest.raises(ValueError, match="rien n'a été écrit"):
        restore(target, "b", path)
    assert len(target.files) == 1
    assert restore(target, "b", path, resume=True) == (2, 1)
    assert target.files["ecole-b/vide.txt"][0] == b"plus recent"
