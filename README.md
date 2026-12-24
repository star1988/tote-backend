# Tote and Trend: Backend API

A multi-user REST API for a tote-bag shop, built with FastAPI and SQLModel. Customers register, log in, browse products and place orders. Admins manage the product catalog. I built it to practice the parts of backend work that tutorials often skip: authentication, data ownership, business rules and automated tests.

**Status:** runs locally in about five minutes (see below). Hosting is currently paused.

## Features

- **Accounts:** registration and login with JWT tokens. Passwords are hashed with bcrypt, and API responses never include the hash.
- **Roles:** regular users and admins. Only admins can create, edit or delete products.
- **Products:** create, read, update and delete, plus search by name or category.
- **Orders:** a logged-in user can place, view and cancel their own orders. Nobody can see another user's orders.
- **Stock safety:** stock is checked and reduced in one atomic database statement, so two simultaneous orders cannot both take the last item.
- **Tests:** a pytest suite that runs against a fresh in-memory database for every test.
- **Interactive docs:** Swagger UI is generated automatically at `/docs`.

## Tech stack

- Python and FastAPI
- SQLModel (SQLAlchemy + Pydantic)
- SQLite for local development, PostgreSQL supported through `DATABASE_URL`
- python-jose (JWT) and passlib with bcrypt
- pytest with FastAPI's `TestClient`

## API overview

| Method | Endpoint | Access | What it does |
|--------|----------|--------|--------------|
| POST | `/users` | Public | Register a new user |
| POST | `/login` | Public | Log in and receive a JWT token |
| GET | `/products/` | Public | List all products |
| GET | `/products/search?q=...` | Public | Search by name or category |
| GET | `/products/{id}` | Public | Get one product |
| POST | `/products/` | Admin | Create a product |
| PUT | `/products/{id}` | Admin | Update a product |
| DELETE | `/products/{id}` | Admin | Delete a product (blocked if it has orders) |
| POST | `/orders/` | Logged-in user | Place an order for the current user |
| GET | `/orders/` | Logged-in user | List your own orders |
| GET | `/orders/{id}` | Logged-in user | Get one of your orders |
| DELETE | `/orders/{id}` | Logged-in user | Cancel your order and restore the stock |

Common responses: `401` not logged in, `403` not an admin, `404` not found (also returned for another user's order, so ids can't be guessed), `400` for business-rule errors such as not enough stock, a duplicate username or email, or cancelling an order twice, and `422` for invalid input such as a negative quantity or a short password.

## Run it locally

```bash
git clone https://github.com/star1988/tote-backend.git
cd tote-backend

python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS / Linux

pip install -r requirements.txt
```

Create a `.env` file in the project folder:

```
SECRET_KEY=put-a-long-random-string-here
```

Generate a good key with `python -c "import secrets; print(secrets.token_hex(32))"`.

`DATABASE_URL` is optional. Without it the app uses a local SQLite file (`database.db`). Set it to a PostgreSQL URL to use Postgres instead.

Start the server:

```bash
uvicorn main:app --reload
```

Open `http://127.0.0.1:8000/docs`. Register with `POST /users`, log in with the **Authorize** button, and try the endpoints.

### Making your first admin

Registration never creates admins, so that nobody can promote themselves. After registering, set the flag in the database, for example with DB Browser for SQLite or this statement:

```sql
UPDATE "user" SET is_admin = 1 WHERE username = 'your_username';
```

On PostgreSQL use `true` instead of `1`. Your existing login token keeps working, because the role is read from the database on every request.

## Running the tests

```bash
pytest
```

The tests use a separate in-memory database and never touch `database.db`. They cover:

- registering, logging in and rejecting a wrong password
- responses never exposing the password or its hash
- admin-only product writes, and invalid product data being rejected
- a user not being able to see another user's order
- rejected orders (too much quantity, negative quantity)
- cancelling an order twice being rejected
- the last item in stock not being sold twice
- duplicate usernames being rejected at registration
- short passwords being rejected at registration

## Design decisions

- **The server decides who and what, the client decides what to buy.** The client sends only `product_id` and `quantity`. The user id comes from the login token and the status is set by the server.
- **Separate models for separate jobs.** `UserCreate` (input), `User` (database table) and `UserPublic` (output) keep passwords and hashes out of places they don't belong.
- **Atomic stock updates.** The order checks and reduces stock with one conditional `UPDATE`, and cancelling claims the order with a conditional status change, so concurrent requests can't oversell or restore stock twice.
- **Ownership returns 404, not 403.** A stranger can't tell which order ids exist.

## Known limitations

- Tables are created at startup, and there are no migrations yet. Changing a model means recreating the database. Alembic would be the next step.
- No pagination on list endpoints.
- Tokens last 60 minutes and there is no refresh token.
- The product catalog is read-only for regular users, but there is no admin management endpoint yet (admins are set directly in the database).
- Not deployed at the moment.
