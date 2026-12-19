from dotenv import load_dotenv
import os


load_dotenv()


from fastapi import FastAPI, Depends, HTTPException
from sqlmodel import SQLModel, Field, create_engine
from sqlmodel import Session, select
from sqlalchemy import update
from typing import Optional
from datetime import datetime, timedelta, timezone
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from contextlib import asynccontextmanager

# --- Auth setup ---
SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")




def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_current_user(token: str = Depends(oauth2_scheme)):
    credentials_exception = HTTPException(
        status_code=401,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    return username




# Database setup
database_url = os.getenv("DATABASE_URL", "sqlite:///database.db")
engine = create_engine(database_url, echo=True)
#print("DATABASE_URL loaded:", database_url)


# --- Models ---
class UserBase(SQLModel):
    username: str = Field(unique = True, index = True)
    email: str = Field(unique = True, index = True)

class User(UserBase, table = True):
    id: Optional[int] = Field(default = None, primary_key = True)
    hashed_password: str
    is_admin: bool = False

class UserCreate(UserBase):
    password: str = Field(min_length=8)

class UserPublic(UserBase):
    id: int

class Product(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    price: float
    stock: int
    category: str

class ProductCreate(SQLModel):
    name: str = Field(min_length=1)
    price: float = Field(gt=0)
    stock: int = Field(ge=0)
    category: str

class Order(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id")
    product_id: int = Field(foreign_key="product.id")
    quantity: int
    status: str = "pending"

class OrderCreate(SQLModel):
    product_id: int
    quantity: int = Field(gt=0)




def create_db_and_tables():
    SQLModel.metadata.create_all(engine)

def get_session():
    with Session(engine) as session:
        yield session



app = FastAPI()


@app.post("/login")
def login(form_data: OAuth2PasswordRequestForm = Depends(), session: Session = Depends(get_session)):
    user = session.exec(
        select(User).where(User.username == form_data.username)
        ).first()

    if not user or not pwd_context.verify(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    access_token = create_access_token(data={"sub": user.username})
    return {"access_token": access_token, "token_type": "bearer"}

def get_current_db_user(username: str = Depends(get_current_user),
                        session: Session = Depends(get_session)):
    user = session.exec(
            select(User).where(User.username == username)
            ).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user

def require_admin(user: User = Depends(get_current_db_user)):
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admins only")
    return user


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Application is starting...")
    create_db_and_tables()




@app.get("/")
def read_root():
    return {"message": "Tote and Trend API is running"}

'''
# --- Multiple Users ---
@app.post("/users")
def create_user(user: User, session: Session = Depends(get_session), current_user: str = Depends(get_current_user)):
    session.add(user)
    session.commit()
    session.refresh(user)
    return user'''

# --- Search products ---
@app.get("/products/search")
def search_products(q: str, session: Session = Depends(get_session)):
    results = session.exec(
        select(Product).where(
            (Product.name.ilike(f"%{q}%")) | (Product.category.ilike(f"%{q}%"))
        )
    ).all()
    return results

# --- Create a product ---
@app.post("/products/")
def create_product(product_in: ProductCreate, session: Session = Depends(get_session), admin: User = Depends(require_admin)):
    product = Product.model_validate(product_in)
    session.add(product)
    session.commit()
    session.refresh(product)
    return product

# --- Get all products ---
@app.get("/products/")
def read_products(session: Session = Depends(get_session)):
    products = session.exec(select(Product)).all()
    return products

# --- Get one product by ID ---
@app.get("/products/{product_id}")
def read_product(product_id: int, session: Session = Depends(get_session)):
    product = session.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product

# --- Update a product ---
@app.put("/products/{product_id}")
def update_product(product_id: int, updated: ProductCreate, session: Session = Depends(get_session), admin: User = Depends(require_admin)):
    product = session.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    product.name = updated.name
    product.price = updated.price
    product.stock = updated.stock
    product.category = updated.category
    session.add(product)
    session.commit()
    session.refresh(product)
    return product


# --- Create an order (with stock check) ---
@app.post("/orders/")
def create_order(order_in: OrderCreate,
                 session: Session = Depends(get_session),
                 current_user: User = Depends(get_current_db_user)):
    product = session.get(Product, order_in.product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    # take the stock only if enough is left, in ONE atomic statement
    result = session.execute(
        update(Product)
        .where(Product.id == order_in.product_id,
               Product.stock >= order_in.quantity)
        .values(stock=Product.stock - order_in.quantity)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=400, detail="Not enough stock")

    db_order = Order(user_id=current_user.id,
                     product_id=order_in.product_id,
                     quantity=order_in.quantity,
                     status="confirmed")
    session.add(db_order)
    session.commit()
    session.refresh(db_order)
    return db_order

# --- Get all orders ---
@app.get("/orders/")
def read_orders(session: Session = Depends(get_session),
                current_user: User = Depends(get_current_db_user)):
    orders = session.exec(
        select(Order).where(Order.user_id == current_user.id)).all()
    return orders

# --- Get one order by ID ---
@app.get("/orders/{order_id}")
def read_order(order_id: int, session: Session = Depends(get_session),
               current_user: User = Depends(get_current_db_user)):
    order = session.get(Order, order_id)
    if not order or order.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

# --- Cancel an order (and restore stock) ---
@app.delete("/orders/{order_id}")
def cancel_order(order_id: int, session: Session = Depends(get_session),
                 current_user: User = Depends(get_current_db_user)):
    order = session.get(Order, order_id)
    if not order or order.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Order not found")

    # only one request can flip confirmed -> cancelled
    claimed = session.execute(
        update(Order)
        .where(Order.id == order_id, Order.status == "confirmed")
        .values(status="cancelled")
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount == 0:
        raise HTTPException(status_code=400, detail="Order already cancelled")

    session.execute(
        update(Product)
        .where(Product.id == order.product_id)
        .values(stock=Product.stock + order.quantity)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return {"message": "Order cancelled and stock restored"}

# --- Delete a product ---
@app.delete("/products/{product_id}")
def delete_product(product_id: int, session: Session = Depends(get_session),
                   admin: User = Depends(require_admin)):
    product = session.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    existing_orders = session.exec(
        select(Order).where(Order.product_id == product_id)
    ).all()
    if existing_orders:
        raise HTTPException(
            status_code=400,
            detail="Cannot delete product with existing orders. Cancel or reassign orders first."
        )
    
    session.delete(product)
    session.commit()
    return {"message": "Product deleted"}

# --- Create a User ---
@app.post("/users", response_model=UserPublic)
def create_user(user_create: UserCreate, session: Session = Depends(get_session)):
    existing = session.exec(
        select(User).where(
            (User.username == user_create.username) | (User.email == user_create.email)
        )
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Username or email already registered")

    db_user = User(
        username=user_create.username,
        email=user_create.email,
        hashed_password=pwd_context.hash(user_create.password),
    )
    session.add(db_user)
    session.commit()
    session.refresh(db_user)
    return db_user