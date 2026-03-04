import os
import pickle
import numpy as np
from cryptography.fernet import Fernet
from config import ENCRYPTION_KEY
from utils.crypto import encrypt_data, decrypt_data

AUTHORIZED_DIR = "authorized_faces"

def migrate():
    if not ENCRYPTION_KEY:
        print("ERROR: ENCRYPTION_KEY not set in .env")
        return
        
    print(f"Starting encryption migration for {AUTHORIZED_DIR}...")
    success_count = 0
    skip_count = 0
    error_count = 0
    
    if not os.path.exists(AUTHORIZED_DIR):
        print(f"Directory {AUTHORIZED_DIR} does not exist.")
        return
        
    for root, dirs, files in os.walk(AUTHORIZED_DIR):
        for file in files:
            if file.endswith('.pkl'):
                path = os.path.join(root, file)
                with open(path, 'rb') as f:
                    data = f.read()
                try:
                    # if this doesn't throw, it's already encrypted
                    decrypt_data(data)
                    print(f"  - [SKIP] {file} is already encrypted.")
                    skip_count += 1
                except Exception:
                    # Not encrypted, process it
                    try:
                        # Validate it's a real pickle file first
                        _ = pickle.loads(data)
                        encrypted_data = encrypt_data(data)
                        with open(path, 'wb') as f:
                            f.write(encrypted_data)
                        print(f"  - [SUCCESS] Encrypted {file}")
                        success_count += 1
                    except Exception as e:
                        print(f"  - [ERROR] Could not process {file}: {e}")
                        error_count += 1
                        
    print(f"\nMigration Complete.")
    print(f"Encrypted: {success_count} | Skipped: {skip_count} | Errors: {error_count}")

if __name__ == '__main__':
    migrate()
