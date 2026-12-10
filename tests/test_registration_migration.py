import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlalchemy.engine import URL

import migrate_registration


class RegistrationMigrationTests(unittest.TestCase):
    def test_relative_sqlite_url_matches_flask_instance_database(self):
        resolved_url, database_path = migrate_registration.resolve_database_url('sqlite:///database.db')
        expected = Path(migrate_registration.BASE_DIR) / 'instance' / 'database.db'
        self.assertEqual(Path(database_path), expected)
        self.assertEqual(Path(resolved_url.database), expected)

    def test_backup_and_migration_preserve_existing_rows(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / 'attendiq.db'
            connection = sqlite3.connect(database_path)
            connection.executescript(
                """
                CREATE TABLE user (
                    id INTEGER PRIMARY KEY,
                    username VARCHAR(150) NOT NULL,
                    password_hash VARCHAR(150) NOT NULL,
                    role VARCHAR(50) NOT NULL
                );
                CREATE TABLE student (id INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE access_log (id INTEGER PRIMARY KEY, student_name TEXT);
                INSERT INTO user VALUES (1, 'faculty1', 'hashed-value', 'Faculty');
                INSERT INTO student VALUES (1, 'Student One');
                INSERT INTO access_log VALUES (1, 'Student One');
                """
            )
            connection.close()

            previous_url = migrate_registration.DATABASE_URL
            migrate_registration.DATABASE_URL = URL.create(
                'sqlite', database=str(database_path)
            ).render_as_string(hide_password=False)
            try:
                migrate_registration.migrate()
                migrated = sqlite3.connect(database_path)
                self.assertEqual(migrated.execute('SELECT COUNT(*) FROM user').fetchone()[0], 1)
                self.assertEqual(migrated.execute('SELECT COUNT(*) FROM student').fetchone()[0], 1)
                self.assertEqual(migrated.execute('SELECT COUNT(*) FROM access_log').fetchone()[0], 1)
                columns = {row[1] for row in migrated.execute('PRAGMA table_info(user)')}
                self.assertTrue({'face_embedding', 'account_status', 'biometric_consent'}.issubset(columns))
                self.assertEqual(migrated.execute('SELECT COUNT(*) FROM staff_registration_request').fetchone()[0], 0)
                migrated.close()

                backups = list(Path(temporary_directory).glob('*.pre-registration-*.bak'))
                self.assertEqual(len(backups), 1)
                backup = sqlite3.connect(backups[0])
                self.assertEqual(backup.execute('SELECT COUNT(*) FROM user').fetchone()[0], 1)
                self.assertEqual(backup.execute('SELECT COUNT(*) FROM student').fetchone()[0], 1)
                self.assertEqual(backup.execute('SELECT COUNT(*) FROM access_log').fetchone()[0], 1)
                backup.close()

                migrate_registration.migrate()
                unchanged = sqlite3.connect(database_path)
                self.assertEqual(unchanged.execute('SELECT COUNT(*) FROM student').fetchone()[0], 1)
                unchanged.close()
            finally:
                migrate_registration.DATABASE_URL = previous_url

    def test_migration_backfills_existing_pending_staff(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / 'legacy-pending.db'
            connection = sqlite3.connect(database_path)
            connection.executescript(
                """
                CREATE TABLE user (
                    id INTEGER PRIMARY KEY,
                    username VARCHAR(150) NOT NULL,
                    password_hash VARCHAR(150) NOT NULL,
                    role VARCHAR(50) NOT NULL,
                    account_status VARCHAR(20) NOT NULL DEFAULT 'active',
                    registered_at DATETIME
                );
                INSERT INTO user (id, username, password_hash, role, account_status, registered_at)
                VALUES (1, 'pending-faculty', 'hash', 'Faculty', 'pending', '2026-12-10 10:00:00');
                INSERT INTO user (id, username, password_hash, role, account_status, registered_at)
                VALUES (2, 'active-faculty', 'hash', 'Faculty', 'active', '2026-12-10 10:00:00');
                """
            )
            connection.close()
            previous_url = migrate_registration.DATABASE_URL
            migrate_registration.DATABASE_URL = URL.create(
                'sqlite', database=str(database_path)
            ).render_as_string(hide_password=False)
            try:
                migrate_registration.migrate()
                migrated = sqlite3.connect(database_path)
                requests = migrated.execute(
                    'SELECT user_id, status FROM staff_registration_request'
                ).fetchall()
                self.assertEqual(requests, [(1, 'pending')])
                self.assertEqual(migrated.execute('SELECT COUNT(*) FROM user').fetchone()[0], 2)
                migrated.close()
            finally:
                migrate_registration.DATABASE_URL = previous_url


if __name__ == '__main__':
    unittest.main()