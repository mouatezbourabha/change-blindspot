import pytest
from shop.storage import MemoryRepository


@pytest.fixture
def repository():
    return MemoryRepository()
