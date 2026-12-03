import pytest

from orderdesk.storage import LocalStorage
from orderdesk.workflow.app import build_app_graph


class OtherCatalogue:
    pass


def test_build_app_graph_requires_writer_and_synonyms_for_other_catalogues(tmp_path) -> None:
    with pytest.raises(TypeError, match="writer and synonyms are required"):
        build_app_graph(LocalStorage(tmp_path), OtherCatalogue(), None)
