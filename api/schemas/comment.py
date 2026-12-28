from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, Field
from typing import Optional, List


class OrderStatusCommentCreate(BaseModel):
    """Request schema for adding a status comment to an order."""
    status: str = Field(..., description="Order status this comment belongs to (e.g. delayed, failed)")
    reason_code: Optional[str] = Field(default=None, description="Standardized reason code (e.g. STOCK_OUT, WEATHER_DELAY)")
    remarks: Optional[str] = Field(default=None, description="Free-form notes from the salesperson")
    created_by: str = Field(..., description="Salesperson who added the comment")


class OrderStatusCommentResponse(BaseModel):
    """Response schema for an order status comment."""
    id: str
    order_id: str
    status: str
    reason_code: Optional[str] = None
    remarks: Optional[str] = None
    created_by: str
    created_at: datetime

    model_config = {
        "from_attributes": True
    }


class OrderCommentList(BaseModel):
    """List of comments for an order."""
    order_id: str
    comments: List[OrderStatusCommentResponse]

    model_config = {
        "from_attributes": True
    }
