import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from main import app, get_session, User


@pytest.fixture(name="client")
def client_fixture():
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
    test_client = TestClient(app)
    test_client.engine = engine
    yield test_client
    app.dependency_overrides.clear()


def register(client, username, password="testpass123"):
    return client.post("/users", json={
        "username": username,
        "email": f"{username}@example.com",
        "password": password,
    })


def auth_headers(client, username):
    register(client, username)
    r = client.post("/login", data={"username": username, "password": "testpass123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def make_admin(client, username):
    headers = auth_headers(client, username)
    with Session(client.engine) as s:
        user = s.exec(select(User).where(User.username == username)).first()
        user.is_admin = True
        s.add(user)
        s.commit()
    return headers


def make_product(client, headers, stock=5):
    r = client.post("/products/", json={
        "name": "Tote", "price": 10.0, "stock": stock, "category": "Bags"
    }, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()

def test_bad_orders_rejected(client):
    admin = make_admin(client, "boss")               # a user who can add products
    user = auth_headers(client, "ali")               # a normal customer
    product = make_product(client, admin, stock=5)   # a product with 5 items
    pid = product["id"]

    # try to buy 10 (we only have 5)
    r = client.post("/orders/", json={"product_id": pid, "quantity": 10}, headers=user)
    assert r.status_code == 400, r.text

    # try to buy -5 (not allowed)
    r = client.post("/orders/", json={"product_id": pid, "quantity": -5}, headers=user)
    assert r.status_code == 422

    # the stock must still be 5
    r = client.get(f"/products/{pid}")
    assert r.json()["stock"] == 5

def test_cancel_twice_fails(client):
    admin = make_admin(client, "boss")
    user = auth_headers(client, "ali")
    product = make_product(client, admin, stock=5)
    pid = product["id"]

    # buy 2
    r = client.post("/orders/", json={"product_id": pid, "quantity": 2}, headers=user)
    assert r.status_code == 200, r.text
    order_id = r.json()["id"]

    # stock should now be 3
    r = client.get(f"/products/{pid}")
    assert r.json()["stock"] == 3

    # cancel it once
    r = client.delete(f"/orders/{order_id}", headers=user)
    assert r.status_code == 200
    r = client.get(f"/products/{pid}")
    assert r.json()["stock"] == 5

    # cancel it again
    r = client.delete(f"/orders/{order_id}", headers=user)
    assert r.status_code == 400
    r = client.get(f"/products/{pid}")
    assert r.json()["stock"] == 5

def test_user_cannot_see_other_users_order(client):

    # set up: an admin, user "a", user "b", a product with stock 5
    admin = make_admin(client, "boss")
    user_a = auth_headers(client, "a")
    user_b = auth_headers(client, "b")
    product = make_product(client, admin, stock=5)
    pid = product["id"]

    # user a buys 2 -> check status 200, keep the order id
    r = client.post("/orders/", json={"product_id": pid, "quantity": 2}, headers=user_a)
    assert r.status_code == 200
    order_id = r.json()["id"]

    # user b lists orders (GET /orders/) -> status 200 and the list is empty []
    r = client.get("/orders/", headers=user_b)
    assert r.status_code == 200
    assert r.json() == []

    # user b reads a's order (GET /orders/{id}) -> status 404
    r = client.get(f"/orders/{order_id}", headers=user_b)
    assert r.status_code == 404


    # user a reads the same order -> status 200 (so the order really exists)
    r = client.get(f"/orders/{order_id}", headers=user_a)
    assert r.status_code == 200
    r = client.get("/orders/", headers=user_a)
    assert r.status_code == 200, r.text
    assert len(r.json()) == 1
    assert r.json()[0]["id"] == order_id

def test_last_item_cannot_be_sold_twice(client):

    # set up: an admin, user "a", user "b", a product with stock 1
    admin = make_admin(client, "boss")
    user_a = auth_headers(client, "a")
    user_b = auth_headers(client, "b")
    product = make_product(client, admin, stock=1)
    pid = product["id"]

    # user a buys 1, which should return 200
    r = client.post("/orders/", json={"product_id": pid, "quantity": 1}, headers = user_a)
    assert r.status_code == 200, r.text

    # b buys 1, which should return 400
    r = client.post("/orders/", json={"product_id": pid, "quantity": 1}, headers = user_b)
    assert r.status_code == 400

    # read the product with GET /products/{pid}, and check that the stock is 0, not -1
    r = client.get(f"/products/{pid}")
    product_now = r.json()
    assert product_now["stock"] == 0

def test_duplicate_username_rejected(client):
    r = register(client, "ali")
    assert r.status_code == 200
    r = register(client, "ali")
    assert r.status_code == 400

def test_short_password_rejected(client):
    r = register(client, "bob", password="abc")
    assert r.status_code == 422

def test_register_login_and_wrong_password(client):
    r = register(client, "sara")
    assert r.status_code == 200

    # correct password: we get a token
    r = client.post("/login", data={"username": "sara", "password": "testpass123"})
    assert r.status_code == 200
    assert "access_token" in r.json()

    # wrong password: no token
    r = client.post("/login", data={"username": "sara", "password": "wrong-password"})
    assert r.status_code == 401


def test_responses_never_expose_password_or_hash(client):
    r = register(client, "sara")
    assert r.status_code == 200
    body = r.json()

    assert body["username"] == "sara"          # the normal fields are there
    assert "hashed_password" not in body       # but never the hash
    assert "password" not in body              # nor the password
    assert "testpass123" not in r.text         # nor the plain text anywhere


def test_only_admin_can_write_products_and_bad_data_rejected(client):
    admin = make_admin(client, "boss")
    user = auth_headers(client, "ali")
    good = {"name": "Tote", "price": 10.0, "stock": 10, "category": "Bags"}

    # no login at all -> 401
    r = client.post("/products/", json=good)
    assert r.status_code == 401

    # normal user cannot create, update or delete -> 403
    r = client.post("/products/", json=good, headers=user)
    assert r.status_code == 403

    # admin can create
    r = client.post("/products/", json=good, headers=admin)
    assert r.status_code == 200
    pid = r.json()["id"]

    r = client.put(f"/products/{pid}", json=good, headers=user)
    assert r.status_code == 403
    r = client.delete(f"/products/{pid}", headers=user)
    assert r.status_code == 403

    # admin sends bad data -> 422, and nothing is saved
    r = client.post("/products/", json={**good, "price": 0}, headers=admin)
    assert r.status_code == 422
    r = client.post("/products/", json={**good, "price": -5}, headers=admin)
    assert r.status_code == 422
    r = client.post("/products/", json={**good, "stock": -1}, headers=admin)
    assert r.status_code == 422

    r = client.get("/products/")
    assert len(r.json()) == 1                  # only the one good product exists