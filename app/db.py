from sqlmodel import Session, SQLModel, create_engine

from .config import settings

connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(settings.database_url, echo=False, connect_args=connect_args)


# Columns added after the initial release. create_all() does not ALTER existing
# SQLite tables, so apply them explicitly on startup.
_EXTRA_LISTITEM_COLUMNS = {
    "image_source": "TEXT",
    "product_url": "TEXT",
    "product_name": "TEXT",
    "product_brand": "TEXT",
    "product_price": "REAL",
    "product_currency": "TEXT",
    "product_tpnb": "TEXT",
    "product_description": "TEXT",
    "product_pack_size": "TEXT",
}


def init_db() -> None:
    SQLModel.metadata.create_all(engine)

    if settings.database_url.startswith("sqlite"):
        with engine.begin() as connection:
            existing = {
                row[1]
                for row in connection.exec_driver_sql("PRAGMA table_info(listitem)").fetchall()
            }
            for column, column_type in _EXTRA_LISTITEM_COLUMNS.items():
                if column not in existing:
                    connection.exec_driver_sql(
                        f"ALTER TABLE listitem ADD COLUMN {column} {column_type}"
                    )


def get_session():
    with Session(engine) as session:
        yield session
