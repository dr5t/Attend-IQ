import os
from datetime import datetime

def log_new_credentials(name, uid, password, role):
    """
    Appends new credentials to the 'Uid and passwords.csh' file.
    
    Args:
        name (str): Full name of the user/student
        uid (str): Username or ERP ID
        password (str): Plaintext password
        role (str): Role (e.g., 'Super Admin', 'Student')
    """
    file_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'Uid and passwords.csh')
    
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M:%S")
    
    # Check if file exists to write header if needed, 
    # but we'll assume it exists and just append for now.
    # If we want to be safe, we can check size.
    
    if not os.path.exists(file_path):
        with open(file_path, 'w') as f:
            f.write(f"{'--- USER/STUDENT CREDENTIALS ---':^110}\n")
            f.write(f"{'Name':<25} | {'Date':<12} | {'Time':<10} | {'ID/Username':<20} | {'Password (Plain)':<20} | {'Role':<15}\n")
            f.write("-" * 115 + "\n")
            
    with open(file_path, 'a') as f:
        f.write(f"{name:<25} | {date_str:<12} | {time_str:<10} | {uid:<20} | {password:<20} | {role:<15}\n")

def initialize_file_if_empty():
    """Ensures the file has the correct headers if it's new or empty."""
    file_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'Uid and passwords.csh')
    if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
        with open(file_path, 'w') as f:
            f.write(f"{'--- USER/STUDENT CREDENTIALS ---':^110}\n")
            f.write(f"{'Name':<25} | {'Date':<12} | {'Time':<10} | {'ID/Username':<20} | {'Password (Plain)':<20} | {'Role':<15}\n")
            f.write("-" * 115 + "\n")
