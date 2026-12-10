import os
import sqlite3
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

load_dotenv()
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ.get('DATABASE_URL') or f"sqlite:///{os.path.join(BASE_DIR, 'database.db')}"


def migrate():
    database_path = make_url(DATABASE_URL).database
    if database_path not in (None, ':memory:'):
        resolved_path = database_path if os.path.isabs(database_path) else os.path.join(os.getcwd(), database_path)
        if not os.path.isfile(resolved_path) or os.path.getsize(resolved_path) == 0:
            raise RuntimeError("Configured SQLite database is missing or empty. Initialize the app database before migrating.")

    engine = create_engine(DATABASE_URL)
    try:
        if engine.dialect.name != "sqlite":
            raise RuntimeError("This migration currently supports the project's SQLite database only.")
        inspector = inspect(engine)
        if not inspector.has_table("user"):
            raise RuntimeError("The user table was not found. Initialize the database before migrating.")

        columns = {
            "full_name": "VARCHAR(150)",
            "email": "VARCHAR(254)",
            "employee_id": "VARCHAR(80)",
            "department": "VARCHAR(100)",
            "designation": "VARCHAR(50)",
            "face_embedding": "BLOB",
            "registration_method": "VARCHAR(30)",
            "registered_at": "DATETIME",
            "account_status": "VARCHAR(20) NOT NULL DEFAULT 'active'",
            "biometric_consent": "BOOLEAN NOT NULL DEFAULT 0",
        }
        existing = {column["name"] for column in inspector.get_columns("user")}
        existing_indexes = {index["name"] for index in inspector.get_indexes("user")}
        required_indexes = {'ix_user_email_unique', 'ix_user_employee_id_unique'}
        needs_migration = bool(set(columns) - existing or required_indexes - existing_indexes)
        if needs_migration:
            timestamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            backup_path = f"{resolved_path}.pre-registration-{timestamp}.bak"
            with sqlite3.connect(resolved_path) as source, sqlite3.connect(backup_path) as backup:
                source.backup(backup)
            print(f"Database backup created: {backup_path}")

        with engine.begin() as connection:
            for column, definition in columns.items():
                if column not in existing:
                    connection.exec_driver_sql(f"ALTER TABLE user ADD COLUMN {column} {definition}")
            connection.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_user_email_unique ON user(email)")
            connection.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_user_employee_id_unique ON user(employee_id)")
        print("Registration and biometric columns are ready.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    migrate()