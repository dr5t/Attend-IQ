import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlalchemy.engine import URL

import migrate_registration


class RegistrationMigrationTests(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()