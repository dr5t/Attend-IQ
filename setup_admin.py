"""One-command setup: rebuilds the Super Admin account and face on a new machine.

Run from the project root:  python setup_admin.py
Everything it writes (.env, database.db) is gitignored.
"""
import os
import secrets
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)

PHOTO = os.path.join(ROOT, '23503.jpg')
USERNAME = 'ayush2005'
PASSWORD = 'ayush@2005'
PROFILE = {
    'full_name': 'Ayush',
    'email': 'ayush2005@college.edu',
    'employee_id': 'ayush2005',
    'department': 'Administration',
}

PLACEHOLDER_KEYS = {'', 'your-secret-key', 'change-me', 'changeme'}


def ensure_env():
    path = os.path.join(ROOT, '.env')
    values = {}
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as handle:
            for line in handle:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, _, value = line.partition('=')
                    values[key.strip()] = value.strip().strip('"').strip("'")
    generated = [key for key in ('SECRET_KEY', 'ENCRYPTION_KEY')
                 if values.get(key, '').lower() in PLACEHOLDER_KEYS]
    if not generated:
        print('[env] existing keys kept')
        return
    with open(path, 'a', encoding='utf-8') as handle:
        for key in generated:
            if key == 'ENCRYPTION_KEY':
                from cryptography.fernet import Fernet
                value = Fernet.generate_key().decode()
            else:
                value = secrets.token_urlsafe(48)
            handle.write(f'\n{key}={value}\n')
    print(f'[env] generated {", ".join(generated)}')


def main():
    ensure_env()
    from dotenv import load_dotenv
    load_dotenv(override=False)

    from app import create_app
    from models import db, User
    from utils.face_handler import (extract_face_embedding, encrypt_face_embedding,
                                    find_duplicate, invalidate_face_cache)

    if not os.path.exists(PHOTO):
        sys.exit(f'[error] {PHOTO} is missing. Pull the repository again.')

    app = create_app()
    with app.app_context():
        db.create_all()
        user = User.query.filter_by(username=USERNAME).first()
        if user is None:
            user = User(
                username=USERNAME,
                password_hash=__import__('werkzeug.security', fromlist=['x']).generate_password_hash(PASSWORD),
                role='Super Admin',
                designation='Super Admin',
                account_status='active',
                registered_at=datetime.utcnow(),
                biometric_consent=True,
                **PROFILE,
            )
            db.session.add(user)
            db.session.flush()
            print(f'[admin] created {USERNAME}')
        else:
            print(f'[admin] {USERNAME} already exists')

        if user.face_embedding:
            print('[face] embedding already present, kept')
        else:
            encoding, location, _, _ = extract_face_embedding(open(PHOTO, 'rb').read())
            duplicate = find_duplicate(encoding, exclude_id=user.id)
            if duplicate:
                sys.exit('[error] that face is already registered to another account')
            user.face_embedding = encrypt_face_embedding(encoding)
            user.registration_method = 'camera'
            print('[face] enrolled from 23503.jpg')

        user.account_status = 'active'
        user.biometric_consent = True
        db.session.commit()
        invalidate_face_cache()
        stored = User.query.filter_by(username=USERNAME).first()
        print(f'[done] {stored.username} / {stored.role} / face={stored.face_embedding is not None}')
        print(f'[login] {USERNAME} and the admin password')

    print('\nStart the app with:  python app.py')


if __name__ == '__main__':
    main()
