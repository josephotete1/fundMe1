import pytest
from api_fixture import create_app
from fastapi.testclient import TestClient
from financial_support import production_database as production_database
from financial_support import provider_settings as provider_settings

from fundme.config import Settings
from fundme.database import Database
from fundme.domain import DEMO_WALLET_ID
from fundme.service import WalletService


@pytest.fixture
def service(tmp_path):
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    service = WalletService(database)
    service.create_demo_wallet(DEMO_WALLET_ID)
    return service


# Give each test a fresh API and database so one test's wallet cannot affect another.
@pytest.fixture
def client(tmp_path):
    app = create_app(
        Settings(environment="test", demo_enabled=True, database_path=tmp_path / "api.sqlite3")
    )
    with TestClient(app) as client:
        yield client
