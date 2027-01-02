from sqlmodel import Session, SQLModel, create_engine

from .config import settings

connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(settings.database_url, echo=False, connect_args=connect_args)


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    # Lightweight SQLite migration for existing installs (create_all doesn't add columns).
    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(listitem)").fetchall()}
            if cols and "category_override" not in cols:
                conn.exec_driver_sql(
                    "ALTER TABLE listitem ADD COLUMN category_override BOOLEAN NOT NULL DEFAULT 0"
                )


def get_session():
    with Session(engine) as session:
        yield session
