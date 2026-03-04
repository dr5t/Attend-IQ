import os
from cryptography.fernet import Fernet
from config import ENCRYPTION_KEY

def get_fernet():
    if not ENCRYPTION_KEY:
        raise ValueError("ENCRYPTION_KEY is missing from environment. System lockdown.")
    return Fernet(ENCRYPTION_KEY.encode())

def encrypt_data(data: bytes) -> bytes:
    """Encrypts bytes. Returns encrypted bytes."""
    f = get_fernet()
    return f.encrypt(data)

def decrypt_data(data: bytes) -> bytes:
    """Decrypts bytes. Returns decrypted bytes."""
    f = get_fernet()
    return f.decrypt(data)
