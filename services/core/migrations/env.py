"""Alembic environment: runs migrations against ATHENA_DATABASE_URL."""

from alembic import context
from sqlalchemy import engine_from_config, pool

from athena.config import get_settings
from athena.db.engine import sqlalchemy_url
from athena.db.tables import Base

config = context.config
config.set_main_option("sqlalchemy.url", sqlalchemy_url(get_settings().database_url))
target_metadata = Base.metadata


def _include_name(name: str | None, type_: str, _parent: object) -> bool:
    # Procrastinate owns its tables (migration 0002); autogenerate must not try to drop them.
    return not (type_ == "table" and name is not None and name.startswith("procrastinate"))


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    with connectable.connect() as connection:
        # Data migrations see the organisation's rows under row-level security (ADR-0019).
        connection.exec_driver_sql(
            "SELECT set_config('app.tenant_id', %s, false)", (get_settings().tenant_id,)
        )
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_name=_include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
