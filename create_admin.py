import os
import getpass
from datetime import datetime
from werkzeug.security import generate_password_hash
from sqlalchemy import or_
from app import create_app
from models import db, User

app = create_app()

with app.app_context():
    db.create_all()

    username = os.getenv('ADMIN_USERNAME')
    password = os.getenv('ADMIN_PASSWORD')

    if not username:
        username = input('Admin username: ').strip()
    if not password:
        password = getpass.getpass('Admin password: ')

    if not username or len(password) < 12:
        raise ValueError('Admin username and a password of at least 12 characters are required.')

    admin = User.query.filter_by(username=username).first()
    if admin and admin.role not in ('Super Admin', 'IT Admin', 'Department Admin', 'Admin', 'admin'):
        raise ValueError('The selected existing account is not an administrator account.')
    profile_fields = {
        'full_name': ('ADMIN_FULL_NAME', 'Admin full name: ', admin.full_name if admin else ''),
        'email': ('ADMIN_EMAIL', 'Official email: ', admin.email if admin else ''),
        'employee_id': ('ADMIN_EMPLOYEE_ID', 'Employee ID: ', admin.employee_id if admin else ''),
        'department': ('ADMIN_DEPARTMENT', 'Department: ', admin.department if admin else ''),
    }
    profile = {}
    for field, (environment_name, prompt, existing_value) in profile_fields.items():
        value = os.getenv(environment_name) or input(prompt).strip() or existing_value
        if not value:
            raise ValueError(f'{field.replace("_", " ").title()} is required.')
        profile[field] = value

    consent = input('Do you consent to encrypted face verification for this account? Type yes: ').strip().lower()
    if consent != 'yes':
        raise ValueError('Biometric consent is required to create a Super Admin account.')

    duplicate = User.query.filter(
        or_(User.email == profile['email'], User.employee_id == profile['employee_id'])
    ).first()
    if duplicate and (not admin or duplicate.id != admin.id):
        raise ValueError('That official email or employee ID is already registered.')

    if admin:
        admin.password_hash = generate_password_hash(password)
        admin.role = 'Super Admin'
        admin.designation = 'Super Admin'
        admin.account_status = 'active'
        for field, value in profile.items():
            setattr(admin, field, value)
        admin.biometric_consent = True
        print('Admin credentials updated.')
    else:
        admin = User(
            username=username,
            password_hash=generate_password_hash(password),
            role='Super Admin',
            designation='Super Admin',
            account_status='active',
            registered_at=datetime.utcnow(),
            biometric_consent=True,
            **profile
        )
        db.session.add(admin)
        print('Admin user created.')

    db.session.commit()
