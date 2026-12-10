import os
from datetime import datetime

LOG_NAME = 'Uid and passwords.csh'
HEADER = (
    f"{'--- ACCOUNT PROVISIONING LOG ---':^100}\n"
    f"{'Name':<25} | {'Date':<12} | {'Time':<10} | {'ID/Username':<20} | {'Role':<15}\n" + "-" * 95 + "\n"
)


def _path():
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), LOG_NAME)


def _ensure(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        with open(path, 'w') as handle:
            handle.write(HEADER)
        os.chmod(path, 0o600)
    return path


def log_new_credentials(name, uid, role):
    path = _ensure(_path())
    now = datetime.now()
    with open(path, 'a') as handle:
        handle.write(f"{name:<25} | {now:%Y-%m-%d} | {now:%H:%M:%S} | {uid:<20} | {role:<15}\n")


def initialize_file_if_empty():
    _ensure(_path())
