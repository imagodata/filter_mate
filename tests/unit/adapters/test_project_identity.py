# -*- coding: utf-8 -*-
"""
2026-12-24: what names a project in FilterMate's database (adapters/project_identity.py): its file name and its folder,
or, stored in a database, its name there and its URI without the password. The URIs are those QGIS writes
(QgsPostgresProjectStorage::encodeUri, QgsGeoPackageProjectStorage::encodeUri).
"""
import pytest

from tests.unit.adapters.test_database_manager_unsaved_project import Project
from tests.unit.adapters.test_purge_stale_projects import _load_database_manager

pytestmark = pytest.mark.unit


def said(path):
    return _load_database_manager().project_file(Project(path))


def test_a_file_has_its_name_and_its_folder():
    found = said("/work/town v1.2.qgz")
    assert found.identity == ("town v1.2.qgz", "/work") and found.file_name == "/work/town v1.2.qgz" and found.on_disk


@pytest.mark.parametrize("path", ("/work/a.qgz", "/a.qgz", "C:/a.qgz", ""))
def test_the_place_of_a_file_is_its_path(path):
    """The places of the splitter were kept under it before (ui/layout/stack_room.py)."""
    folder = path.rsplit("/", 1)[0] + ("/" if path.count("/") == 1 else "") if path else ""  # QFileInfo::absolutePath
    module = _load_database_manager()
    assert module.ProjectFile(path.rsplit("/", 1)[-1], folder, path, bool(path)).place == path


def test_a_project_never_saved_has_no_name():
    assert said("").identity == ("", "") and not said("").on_disk


@pytest.mark.parametrize("uri, name", [
    ("geopackage:/data/town.gpkg?projectName=Plan%20de%20ville", "Plan de ville"),
    ("postgresql://localhost:5432?sslmode=disable&dbname=sig&schema=public&project=a%2Fb", "a/b"),
    ("oracle:somewhere/else", "else"), ("odd:", "odd:")])
def test_a_project_in_a_database_has_its_name_there(uri, name):
    assert said(uri).identity == (name, uri) and not said(uri).on_disk


def test_the_password_is_not_kept_and_a_new_one_is_the_same_project():
    one, other = (said(f"postgresql://me:{word}@host:5432?dbname=sig&schema=public&project=town")
                  for word in ("s3cret", "changed"))
    assert "s3cret" not in one.folder and one.identity == other.identity and one.place == one.folder == other.place
    assert one.identity != said("postgresql://me:s3cret@host:5432?dbname=sig&schema=other&project=town").identity
