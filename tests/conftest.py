import pytest
@pytest.fixture(name="mock_bluetooth_adapters",scope="session")
def _bt(): yield
