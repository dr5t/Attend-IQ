import csv
import os
from datetime import datetime
from models import db, AccessLog, AuditLog
from flask import has_request_context

LOG_FILE = "logs/access_log.csv"

def log_audit(user_name, role, action, details=""):
    try:
        if has_request_context():
            log = AuditLog(
                user_name=user_name,
                role=role,
                action=action,
                details=details,
                timestamp=datetime.utcnow()
            )
            db.session.add(log)
            db.session.commit()
    except Exception as e:
        print(f"Error logging audit to DB: {e}")

def log_to_db(name, role, status, snapshot_path=None, entry_type='IN', flags='', subject=None, faculty=None, room=None):
    
    try:
        log = AccessLog(
            student_name=name,
            role=role,
            status=status,
            snapshot_path=snapshot_path,
            entry_type=entry_type,
            attendance_flags=flags,
            subject=subject,
            faculty=faculty,
            room=room,
            timestamp=datetime.utcnow()
        )
        db.session.add(log)
        db.session.commit()
    except Exception as e:
        print(f"Error logging to DB: {e}")

def initialize_log():
    if not os.path.exists("logs"):
        os.makedirs("logs", exist_ok=True)
        
    if not os.path.exists(LOG_FILE):
        with open(LOG_FILE, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Date", "Time", "Status", "Name", "ImageFile"])

def log_event(status, name, image_file="N/A"):
   
    try:
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M:%S")

        with open(LOG_FILE, 'a', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([timestamp, date_str, time_str, status, name, image_file])
    except Exception as e:
        print(f"CSV Log Error: {e}")

    
    role = "unknown"
    if status == "Unauthorized":
        role = "intruder"
    else:
        lower_name = name.lower()
        if "admin" in lower_name:
            role = "admin"
        elif "staff" in lower_name:
            role = "staff"
        elif "erp" in lower_name: 
            role = "student"
        else:
            role = "student" 
    if has_request_context():
        log_to_db(name, role, status, image_file if image_file != "N/A" else None)
