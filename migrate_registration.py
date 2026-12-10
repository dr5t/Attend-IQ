from sqlalchemy import inspect
from app import create_app
from models import db


def migrate():
    app = create_app()
    with app.app_context():
        if db.engine.dialect.name != "sqlite":
            raise RuntimeError("This migration currently supports the project's SQLite database only.")
        inspector = inspect(db.engine)
        if not inspector.has_table("user"):
            raise RuntimeError("The user table was not found. Run the application once before migrating.")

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
        with db.engine.begin() as connection:
            for column, definition in columns.items():
                if column not in existing:
                    connection.exec_driver_sql(f"ALTER TABLE user ADD COLUMN {column} {definition}")
            connection.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_user_email_unique ON user(email)")
            connection.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_user_employee_id_unique ON user(employee_id)")
        print("Registration and biometric columns are ready.")


if __name__ == "__main__":
    migrate()