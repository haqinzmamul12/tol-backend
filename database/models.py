from __future__ import annotations

from sqlalchemy import Column, Integer, String, Boolean, DateTime, create_engine, ForeignKey, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from datetime import datetime
import uuid

# Database configuration
SQLALCHEMY_DATABASE_URL = "sqlite:///./telecom.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


# SQLAlchemy User model
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, nullable=False, index=True)
    email = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.utcnow())


# SQLAlchemy Order model
class Order(Base):
    __tablename__ = "orders"

    id = Column(String, primary_key=True, index=True, default=lambda: uuid.uuid4().hex[:7])
    customer_id = Column(Integer, index=True, nullable=False)
    phone_number = Column(String, nullable=False)
    plan_type = Column(String, nullable=False)
    status = Column(String, default="placed", nullable=False)
    accessories = Column(String, nullable=True, default=None)
    description = Column(String, nullable=True, default=None)
    contract_term = Column(String, nullable=True, default=None)
    has_existing_line = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: datetime.utcnow())
    updated_at = Column(DateTime, default=lambda: datetime.utcnow())

    comments = relationship("OrderStatusComment", back_populates="order", cascade="all, delete-orphan")


# SQLAlchemy Order status comment model
class OrderStatusComment(Base):
    __tablename__ = "order_status_comments"

    id = Column(String, primary_key=True, index=True, default=lambda: uuid.uuid4().hex[:7])
    order_id = Column(String, ForeignKey("orders.id"), index=True, nullable=False)
    status = Column(String, nullable=False)
    reason_code = Column(String, nullable=True)
    remarks = Column(Text, nullable=True)
    created_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.utcnow())

    order = relationship("Order", back_populates="comments")


# Create database tables on import
Base.metadata.create_all(bind=engine)


# Dependency to get database session
def get_db():
    """Dependency to get DB session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()