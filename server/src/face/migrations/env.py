"""Lets Alembic use the app's own connection and tables."""

from alembic import context
from sqlalchemy import Connection

from face.tables import Table

connection: Connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=Table.metadata)
context.run_migrations()
