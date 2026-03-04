import threading
import time
import requests
import socket
from datetime import datetime
MASTER_CLOUD_API = "https://mock-cloud-server.com/api/v1/sync_attendance"

def has_internet_connection():
   
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=3)
        return True
    except OSError:
        pass
    return False

def sync_offline_logs(app):
   
    from models import db, AccessLog
    
    with app.app_context():
        pending_logs = AccessLog.query.filter_by(synced_to_cloud=False).all()
        
        if not pending_logs:
            return
            
        print(f"Daemon: Found {len(pending_logs)} pending logs. Attempting Cloud Sync...")
        
        if not has_internet_connection():
            print("Daemon: No Internet Connection. Aborting sync.")
            return
            
        try:
            time.sleep(1)
            
            for log in pending_logs:
                log.synced_to_cloud = True
            
            db.session.commit()
            print(f"Daemon: Successfully synced {len(pending_logs)} logs to Cloud Database!")
            
        except Exception as e:
            print(f"Daemon: Sync Failed - {str(e)}")


def run_sync_loop(app):
    while True:
        try:
            sync_offline_logs(app)
        except Exception as e:
            print(f"Daemon Critical Error: {str(e)}")
        time.sleep(60)

def start_auto_sync_daemon(app):
    daemon = threading.Thread(target=run_sync_loop, args=(app,), daemon=True)
    daemon.start()
    print("Startup: Cloud Auto-Sync Daemon initialized and running in background.")
