from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    password_hash: str | None = None  # only used in local auth mode
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ListItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    name_norm: str = Field(index=True)
    category: str = Field(default="Other", index=True)
    image_url: str | None = None
    image_source: str | None = None
    product_url: str | None = None
    product_name: str | None = None
    product_brand: str | None = None
    product_price: float | None = None
    product_currency: str | None = None
    product_tpnb: str | None = None
    product_description: str | None = None
    product_pack_size: str | None = None
    checked: bool = Field(default=False, index=True)
    quantity: int = Field(default=1)
    added_by_email: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
