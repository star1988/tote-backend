'''def add(a, b):
    return a + b

def test_add():
    assert add(2, 3) == 5

import pytest

@pytest.fixture
def numbers():
    return [1, 2, 3]

def test_sum(numbers):
    assert sum(numbers) == 6

def test_length(numbers):
    assert len(numbers) == 4'''

import pytest
from main import app, get_session
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session, create_engine
from sqlalchemy.pool import StaticPool

@pytest.fixture(name="client")
def client_fixture():
    # a brand-new, in-memory database for every test
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def get_session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = get_session_override
    yield TestClient(app)
    app.dependency_overrides.clear()

def register(client, username, password="testpass123"):
    return client.post("/users", json={
        "username": username,
        "email": f"{username}@example.com",
        "password": password,
    })

def login(client, username,password="123"):
    return client.post("/login" ,data = {"username":username, "password":password})

def test_register_hides_hash(client):
    response = register(client, "ali")
    assert response.status_code == 200
    assert "hashed_password" not in response.json()

def test_login_wrong_password(client):
    register(client, "ali")
    response = login(client, "ali", "testpass123")
    assert response.status_code == 200