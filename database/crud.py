from database.models import User, Order, OrderStatusComment
from datetime import datetime
from database.models import User, Order, OrderStatusComment, RawPDF, RawPDFPage, PdfChunk, PdfMarkdown


# User functions
def get_user_by_username(session, username):
    """Get user by username from database"""
    return session.query(User).filter(User.username == username).first()


def get_user_by_email(session, email):
    """Get user by email from database"""
    return session.query(User).filter(User.email == email).first()


def create_user(session, username, email, hashed_password):
    """Create new user in database"""
    db_user = User(username=username, email=email, hashed_password=hashed_password)
    session.add(db_user)
    session.commit()
    session.refresh(db_user)
    return db_user


def hash_password(password):
    """Hash password using SHA-256"""
    import hashlib
    salt = "telecom-salt-2024"
    return hashlib.sha256((password + salt).encode()).hexdigest()


def verify_password(password, hashed_password):
    """Verify password against stored hash"""
    return hash_password(password) == hashed_password


# Order functions
def get_orders(session, customer_id=None):
    """Get orders, optionally filtered by customer_id."""
    query = session.query(Order)
    if customer_id:
        query = query.filter(Order.customer_id == customer_id)
    return query.all()


def get_order(session, order_id):
    """Get order by ID."""
    return session.query(Order).filter(Order.id == order_id).first()


def place_order(session, customer_id, phone_number, plan_type, accessories=None, description=None, contract_term=None, has_existing_line=False):
    """Create a new order."""
    from datetime import datetime
    # Convert accessories list to comma-separated string for SQLite storage
    if accessories:
        accessories_str = ",".join(accessories)
    else:
        accessories_str = None
    db_order = Order(
        customer_id=customer_id,
        phone_number=phone_number,
        plan_type=plan_type,
        status="placed",
        accessories=accessories_str,  # Store as comma-separated string in DB
        description=description,
        contract_term=contract_term,
        has_existing_line=has_existing_line,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    session.add(db_order)
    session.commit()
    session.refresh(db_order)
    return db_order


def update_order_status(session, order_id, new_status):
    """Update order status with validation."""
    # Valid status transitions
    valid_transitions = {
        "placed": ["confirmed", "cancelled"],
        "confirmed": ["processing"],
        "processing": ["shipping", "cancelled"],
        "shipping": ["delivered", "cancelled"],
        "delivered": [],  # Terminal state
        "cancelled": [],  # Terminal state
    }
    
    order = get_order(session, order_id)
    if not order:
        return None
    
    # Validate transition
    current_status = order.status
    allowed_next = valid_transitions.get(current_status, [])
    if new_status not in allowed_next:
        return None  # Invalid transition
    
    order.status = new_status
    order.updated_at = datetime.utcnow()
    session.commit()
    session.refresh(order)
    return order


# Order status comment functions
def add_order_comment(session, order_id, status, reason_code, remarks, created_by):
    """Add a status comment/remark to an order."""
    db_comment = OrderStatusComment(
        order_id=order_id,
        status=status,
        reason_code=reason_code,
        remarks=remarks,
        created_by=created_by,
    )
    session.add(db_comment)
    session.commit()
    session.refresh(db_comment)
    return db_comment


def get_order_comments(session, order_id):
    """Get all comments for an order, ordered by created_at descending."""
    return (
        session.query(OrderStatusComment)
        .filter(OrderStatusComment.order_id == order_id)
        .order_by(OrderStatusComment.created_at.desc())
        .all()
    )


# Raw PDF ingestion functions
def create_raw_pdf(session, source_url, file_name, file_size=None):
    """Create a raw PDF tracking record with status=pending."""
    db_pdf = RawPDF(source_url=source_url, file_name=file_name, file_size=file_size, status="pending")
    session.add(db_pdf)
    session.commit()
    session.refresh(db_pdf)
    return db_pdf


def get_raw_pdf_by_url(session, source_url):
    """Get raw PDF record by source URL."""
    return session.query(RawPDF).filter(RawPDF.source_url == source_url).first()


def get_raw_pdf_by_id(session, pdf_id):
    """Get raw PDF record by ID."""
    return session.query(RawPDF).filter(RawPDF.id == pdf_id).first()


def update_raw_pdf_status(session, db_pdf, status, local_path=None, error_message=None):
    """Update raw PDF status after download attempt."""
    db_pdf.status = status
    if local_path is not None:
        db_pdf.local_path = local_path
    if status == "downloaded":
        from datetime import datetime
        db_pdf.downloaded_at = datetime.utcnow()
    if error_message is not None:
        db_pdf.error_message = error_message
    session.commit()
    session.refresh(db_pdf)
    return db_pdf


def list_raw_pdfs(session):
    """List all tracked raw PDFs."""
    return session.query(RawPDF).order_by(RawPDF.created_at.desc()).all()


# Raw PDF page tracking functions
def create_raw_pdf_page(session, raw_pdf_id, page_number, page_status, char_count=None, error_message=None, elements_json=None):
    """Create a page tracking record."""
    db_page = RawPDFPage(
        raw_pdf_id=raw_pdf_id,
        page_number=page_number,
        page_status=page_status,
        char_count=char_count,
        error_message=error_message,
        elements_json=elements_json,
        processed_at=datetime.utcnow(),
    )
    session.add(db_page)
    session.commit()
    session.refresh(db_page)
    return db_page


def get_pages_by_raw_pdf(session, raw_pdf_id):
    """Get all page records for a raw PDF, ordered by page number."""
    return (
        session.query(RawPDFPage)
        .filter(RawPDFPage.raw_pdf_id == raw_pdf_id)
        .order_by(RawPDFPage.page_number)
        .all()
    )


def get_pages_with_elements(session, raw_pdf_id):
    """Get all pages with their serialized elements for a raw PDF, ordered by page number."""
    return (
        session.query(RawPDFPage)
        .filter(RawPDFPage.raw_pdf_id == raw_pdf_id)
        .order_by(RawPDFPage.page_number)
        .all()
    )



def delete_pages_by_raw_pdf(session, raw_pdf_id):
    """Delete all page records for a raw PDF (used for re-processing)."""
    session.query(RawPDFPage).filter(RawPDFPage.raw_pdf_id == raw_pdf_id).delete()
    session.commit()


# PdfMarkdown functions
def create_pdf_markdown(session, raw_pdf_id, markdown, total_pages=None, char_count=None):
    """Create or update markdown output for a raw PDF."""
    existing = session.query(PdfMarkdown).filter(PdfMarkdown.raw_pdf_id == raw_pdf_id).first()
    if existing:
        existing.markdown = markdown
        existing.total_pages = total_pages
        existing.char_count = char_count
        existing.updated_at = datetime.utcnow()
        session.commit()
        session.refresh(existing)
        return existing

    db_markdown = PdfMarkdown(
        raw_pdf_id=raw_pdf_id,
        markdown=markdown,
        total_pages=total_pages,
        char_count=char_count,
    )
    session.add(db_markdown)
    session.commit()
    session.refresh(db_markdown)
    return db_markdown


def get_pdf_markdown_by_raw_pdf(session, raw_pdf_id):
    """Get markdown output for a raw PDF."""
    return session.query(PdfMarkdown).filter(PdfMarkdown.raw_pdf_id == raw_pdf_id).first()


def delete_pdf_markdown_by_raw_pdf(session, raw_pdf_id):
    """Delete markdown output for a raw PDF (used for re-processing/clear-on-rerun)."""
    session.query(PdfMarkdown).filter(PdfMarkdown.raw_pdf_id == raw_pdf_id).delete()
    session.commit()