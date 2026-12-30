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


# SQLAlchemy Raw PDF ingestion model
class RawPDF(Base):
    __tablename__ = "raw_pdfs"

    id = Column(String, primary_key=True, index=True, default=lambda: uuid.uuid4().hex[:7])
    source_url = Column(String, unique=True, nullable=False, index=True)
    file_name = Column(String, nullable=False)
    file_size = Column(Integer, nullable=True)
    status = Column(String, default="pending", nullable=False)  # pending, downloaded, failed
    local_path = Column(String, nullable=True)
    downloaded_at = Column(DateTime, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.utcnow())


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


# SQLAlchemy Raw PDF page tracking model
class RawPDFPage(Base):
    __tablename__ = "raw_pdf_pages"

    id = Column(String, primary_key=True, index=True, default=lambda: uuid.uuid4().hex[:7])
    raw_pdf_id = Column(String, ForeignKey("raw_pdfs.id"), index=True, nullable=False)
    page_number = Column(Integer, nullable=False)
    page_status = Column(String, nullable=False)  # ok, blank, corrupted, skipped
    char_count = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)
    elements_json = Column(Text, nullable=True)  # serialized Unstructured.io elements
    processed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.utcnow())

    raw_pdf = relationship("RawPDF")


# SQLAlchemy PDF chunk model
class PdfChunk(Base):
    __tablename__ = "pdf_chunks"

    id = Column(String, primary_key=True, index=True, default=lambda: uuid.uuid4().hex[:7])
    raw_pdf_id = Column(String, ForeignKey("raw_pdfs.id"), index=True, nullable=False)
    page_number = Column(Integer, nullable=False)
    chunk_index = Column(Integer, nullable=False)
    chunk_type = Column(String, nullable=False)  # text, table, picture, formula, header, footer
    chunk_text = Column(Text, nullable=False)
    char_count = Column(Integer, nullable=True)
    element_bbox = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.utcnow())

    raw_pdf = relationship("RawPDF")


# SQLAlchemy PDF markdown output model
class PdfMarkdown(Base):
    __tablename__ = "pdf_markdowns"

    id = Column(String, primary_key=True, index=True, default=lambda: uuid.uuid4().hex[:7])
    raw_pdf_id = Column(String, ForeignKey("raw_pdfs.id"), index=True, nullable=False, unique=True)
    markdown = Column(Text, nullable=False)
    total_pages = Column(Integer, nullable=True)
    char_count = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.utcnow())
    updated_at = Column(DateTime, default=lambda: datetime.utcnow())

    raw_pdf = relationship("RawPDF")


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