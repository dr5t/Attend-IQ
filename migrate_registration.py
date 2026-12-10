import os
import sqlite3
import uuid
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

load_dotenv()
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ.get('DATABASE_URL') or f"sqlite:///{os.path.join(BASE_DIR, 'database.db')}"


def resolve_database_url(database_url):
    url = make_url(database_url)
    database_path = url.database
    if url.drivername.startswith('sqlite') and database_path not in (None, ':memory:') and not os.path.isabs(database_path):
        database_path = os.path.join(BASE_DIR, 'instance', database_path)
        url = url.set(database=database_path)
    return url, database_path


def migrate():
    database_url, database_path = resolve_database_url(DATABASE_URL)
    if database_path not in (None, ':memory:'):
        resolved_path = database_path
        if not os.path.isfile(resolved_path) or os.path.getsize(resolved_path) == 0:
            raise RuntimeError("Configured SQLite database is missing or empty. Initialize the app database before migrating.")

    engine = create_engine(database_url)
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
        request_table_exists = inspector.has_table('staff_registration_request')
        needs_migration = bool(set(columns) - existing or required_indexes - existing_indexes or not request_table_exists)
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
            connection.exec_driver_sql("""
                CREATE TABLE IF NOT EXISTS staff_registration_request (
                    id INTEGER PRIMARY KEY,
                    request_code VARCHAR(36) NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL UNIQUE REFERENCES user(id) ON DELETE CASCADE,
                    status VARCHAR(30) NOT NULL DEFAULT 'pending',
                    submitted_at DATETIME NOT NULL,
                    reviewed_by_admin_id INTEGER REFERENCES user(id) ON DELETE SET NULL,
                    reviewed_at DATETIME,
                    rejection_reason TEXT,
                    correction_message TEXT
                )
            """)
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_staff_registration_request_status ON staff_registration_request(status)")
            pending_users = connection.exec_driver_sql("""
                SELECT id, registered_at FROM user
                WHERE account_status = 'pending'
                  AND role IN ('Faculty', 'Department Staff')
                  AND id NOT IN (SELECT user_id FROM staff_registration_request)
            """).fetchall()
            for user_id, submitted_at in pending_users:
                connection.exec_driver_sql(
                    "INSERT INTO staff_registration_request (request_code, user_id, status, submitted_at) VALUES (?, ?, 'pending', COALESCE(?, CURRENT_TIMESTAMP))",
                    (str(uuid.uuid4()), user_id, submitted_at)
                )
        print("Registration and biometric columns are ready.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    migrate()