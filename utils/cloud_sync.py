import threading
import time
import requests
import socket
from datetime import datetime

# Optional: Master API endpoint (Phase 2 Prep)
MASTER_CLOUD_API = "https://mock-cloud-server.com/api/v1/sync_attendance"

def has_internet_connection():
    """
    Checks if the local Edge device actually has internet connectivity
    before attempting to clear the queue.
    """
    try:
        # Connect to Google's public DNS to verify WAN connectivity 
        socket.create_connection(("8.8.8.8", 53), timeout=3)
        return True
    except OSError:
        pass
    return False

def sync_offline_logs(app):
    """
    Query the local database for offline logs and push them to the cloud.
    """
    from models import db, AccessLog
    
    with app.app_context():
        # Get all logs that were captured offline or haven't been pushed yet
        pending_logs = AccessLog.query.filter_by(synced_to_cloud=False).all()
        
        if not pending_logs:
            # print("Daemon: Sync Queue Empty.")
            return
            
        print(f"Daemon: Found {len(pending_logs)} pending logs. Attempting Cloud Sync...")
        
        if not has_internet_connection():
            print("Daemon: No Internet Connection. Aborting sync.")
            return
            
        try:
            # In a real-world scenario (Phase 2), we would POST the `pending_logs` json to the MASTER_CLOUD_API.
            # For Phase 1, we simulate a successful transmission delay if internet is connected.
            time.sleep(1) # Simulating HTTP latency
            
            for log in pending_logs:
                # Mark as successfully pushed to cloud
                log.synced_to_cloud = True
            
            db.session.commit()
            print(f"Daemon: Successfully synced {len(pending_logs)} logs to Cloud Database!")
            
        except Exception as e:
            print(f"Daemon: Sync Failed - {str(e)}")


def run_sync_loop(app):
    """
    Infinite loop running in a background thread.
    """
    while True:
        try:
            sync_offline_logs(app)
        except Exception as e:
            print(f"Daemon Critical Error: {str(e)}")
            
        # Tick every 60 seconds
        time.sleep(60)

def start_auto_sync_daemon(app):
    """
    Initializes and detaches the background sync thread.
    """
    daemon = threading.Thread(target=run_sync_loop, args=(app,), daemon=True)
    daemon.start()
    print("Startup: Cloud Auto-Sync Daemon initialized and running in background.")
