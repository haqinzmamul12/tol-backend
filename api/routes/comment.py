from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database.crud import (
    get_order as get_order_crud,
    add_order_comment,
    get_order_comments,
)
from database.models import get_db
from api.schemas.comment import OrderStatusCommentCreate, OrderStatusCommentResponse


router = APIRouter(prefix="/orders")


@router.post("/{order_id}/comments", response_model=OrderStatusCommentResponse, status_code=status.HTTP_201_CREATED)
def add_comment(order_id: str, comment: OrderStatusCommentCreate, db: Session = Depends(get_db)):
    """Add a status comment/remark to an order."""
    db_order = get_order_crud(db, order_id)
    if not db_order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found"
        )
    return add_order_comment(
        session=db,
        order_id=order_id,
        status=comment.status,
        reason_code=comment.reason_code,
        remarks=comment.remarks,
        created_by=comment.created_by,
    )


@router.get("/{order_id}/comments", response_model=List[OrderStatusCommentResponse])
def list_comments(order_id: str, db: Session = Depends(get_db)):
    """Get all status comments for an order."""
    db_order = get_order_crud(db, order_id)
    if not db_order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found"
        )
    return get_order_comments(db, order_id)
