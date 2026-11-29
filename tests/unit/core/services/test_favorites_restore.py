# -*- coding: utf-8 -*-
"""FavoritesService.restore_favorite: a favorite the agent made and Undo took away comes back as it was (5.1.4)."""
import pytest

from core.domain.favorites_manager import FavoritesManager
from core.services.favorites_service import FavoritesService

pytestmark = pytest.mark.unit

PROJECT_UUID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def service(tmp_path):
    favorites = FavoritesService(FavoritesManager())
    favorites._project = staticmethod(lambda _project: None)
    favorites.set_database(str(tmp_path / "fm.sqlite"), PROJECT_UUID)
    favorites._mirror_to_project = lambda *_args: None
    return favorites


def test_it_comes_back_with_its_id_its_fields_and_its_dates(service):
    favorite_id = service.add_favorite("Kept", '"rank" < 5', layer_name="parcelles", layer_id="L1",
                                       description="from the agent")
    data = service.get_favorite(favorite_id).to_dict()
    assert service.remove_favorite(favorite_id) and service.get_favorite(favorite_id) is None
    assert service.restore_favorite(data) is True
    back = service.get_favorite(favorite_id)
    assert back.to_dict() == data and back.created_at == data["created_at"]


def test_nothing_is_written_when_its_id_or_its_name_is_taken(service):
    favorite_id = service.add_favorite("Kept", '"rank" < 5')
    data = service.get_favorite(favorite_id).to_dict()
    assert service.restore_favorite(data) is False  # still there
    service.remove_favorite(favorite_id)
    other = service.add_favorite("Kept", '"rank" < 9')  # another one took the name
    assert service.restore_favorite(data) is False
    assert service.get_favorite(other).expression == '"rank" < 9' and service.count == 1


def test_it_says_so_when_the_service_has_no_manager():
    favorites = FavoritesService(None)
    favorites._favorites_manager = None
    assert favorites.restore_favorite({"id": "x", "name": "n"}) is False


def test_what_comes_back_shares_nothing_with_the_record(service):
    favorite_id = service.add_favorite("Kept", '"rank" < 5', spatial_config={"a": [1]}, tags=["t"])
    data = service.get_favorite(favorite_id).to_dict()
    service.remove_favorite(favorite_id)
    service.restore_favorite(data)
    service.get_favorite(favorite_id).spatial_config["a"].append(2)
    assert data["spatial_config"] == {"a": [1]}
