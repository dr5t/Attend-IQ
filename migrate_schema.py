"""
One-time migration script to add missing columns and tables to the existing SQLite database.
Run with: .venv/bin/python3 migrate_schema.py
"""
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), 'database.db')

if not os.path.exists(DB_PATH):
    # Try root-level db
    DB_PATH = os.path.join(os.path.dirname(__file__), 'attendance.db')

print(f"[MIGRATE] Using database: {DB_PATH}")

conn = sqlite3.connect(DB_PATH)
cursor = conn.cursor()

def column_exists(table, column):
    cursor.execute(f"PRAGMA table_info({table})")
    return any(row[1] == column for row in cursor.fetchall())

def table_exists(table):
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
    return cursor.fetchone() is not None

# --- User table migrations ---
if not column_exists('user', 'requires_reenrollment'):
    cursor.execute("ALTER TABLE user ADD COLUMN requires_reenrollment BOOLEAN DEFAULT 0")
    print("[OK] Added user.requires_reenrollment")

# --- Student table migrations ---
if not column_exists('student', 'requires_reenrollment'):
    cursor.execute("ALTER TABLE student ADD COLUMN requires_reenrollment BOOLEAN DEFAULT 0")
    print("[OK] Added student.requires_reenrollment")

# --- DepartmentRule table migrations ---
if table_exists('department_rule'):
    if not column_exists('department_rule', 'latitude'):
        cursor.execute("ALTER TABLE department_rule ADD COLUMN latitude FLOAT")
        print("[OK] Added department_rule.latitude")
    if not column_exists('department_rule', 'longitude'):
        cursor.execute("ALTER TABLE department_rule ADD COLUMN longitude FLOAT")
        print("[OK] Added department_rule.longitude")
    if not column_exists('department_rule', 'radius'):
        cursor.execute("ALTER TABLE department_rule ADD COLUMN radius FLOAT DEFAULT 200.0")
        print("[OK] Added department_rule.radius")

# --- GeofenceZone table ---
if not table_exists('geofence_zone'):
    cursor.execute("""
        CREATE TABLE geofence_zone (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(150) NOT NULL,
            zone_type VARCHAR(50) DEFAULT 'Classroom',
            coordinates_json TEXT NOT NULL
        )
    """)
    print("[OK] Created geofence_zone table")

# --- AccessLog migrations ---
if table_exists('access_log'):
    if not column_exists('access_log', 'synced_to_cloud'):
        cursor.execute("ALTER TABLE access_log ADD COLUMN synced_to_cloud BOOLEAN DEFAULT 0")
        print("[OK] Added access_log.synced_to_cloud")
    if not column_exists('access_log', 'subject'):
        cursor.execute("ALTER TABLE access_log ADD COLUMN subject VARCHAR(100)")
        print("[OK] Added access_log.subject")
    if not column_exists('access_log', 'faculty'):
        cursor.execute("ALTER TABLE access_log ADD COLUMN faculty VARCHAR(100)")
        print("[OK] Added access_log.faculty")
    if not column_exists('access_log', 'room'):
        cursor.execute("ALTER TABLE access_log ADD COLUMN room VARCHAR(100)")
        print("[OK] Added access_log.room")

# --- FaceAccuracyLog table ---
if not table_exists('face_accuracy_log'):
    cursor.execute("""
        CREATE TABLE face_accuracy_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_type VARCHAR(50),
            user_name VARCHAR(150),
            euclidean_distance FLOAT,
            lighting_condition VARCHAR(50),
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    print("[OK] Created face_accuracy_log table")

# --- SystemSettings table ---
if not table_exists('system_settings'):
    cursor.execute("""
        CREATE TABLE system_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emergency_mode BOOLEAN DEFAULT 0,
            emergency_message VARCHAR(500) DEFAULT 'EMERGENCY: Please follow emergency protocols immediately.'
        )
    """)
    cursor.execute("INSERT INTO system_settings (emergency_mode) VALUES (0)")
    print("[OK] Created system_settings table")

conn.commit()
conn.close()
print("\n[MIGRATE] All schema migrations applied successfully!")
