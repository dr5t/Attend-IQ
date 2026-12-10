from sqlalchemy import inspect, text
from models import db

REQUIRED_COLUMNS = {
    'user': {
        'face_embedding': 'BLOB',
        'face_encoding_path': 'VARCHAR(255)',
        'registration_method': 'VARCHAR(30)',
        'registered_at': 'DATETIME',
        'requires_reenrollment': 'BOOLEAN DEFAULT 0',
        'biometric_consent': 'BOOLEAN DEFAULT 0',
        'account_status': "VARCHAR(20) DEFAULT 'active'",
    },
    'student': {'requires_reenrollment': 'BOOLEAN DEFAULT 0'},
}


def apply_schema_updates():
    engine = db.engine
    if engine.dialect.name != 'sqlite':
        return
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table, columns in REQUIRED_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {column['name'] for column in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in present:
                    connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {name} {ddl}'))
