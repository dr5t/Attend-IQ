import os
import getpass
from werkzeug.security import generate_password_hash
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
        password = getpass.getpass('Admin password: ').strip()

    if not username or not password:
        raise ValueError('Admin username and password are required.')

    admin = User.query.filter_by(username=username).first()
    hashed_pw = generate_password_hash(password)

    if admin:
        admin.password_hash = hashed_pw
        admin.role = 'Super Admin'
        print('Admin credentials updated.')
    else:
        admin = User(username=username, password_hash=hashed_pw, role='Super Admin')
        db.session.add(admin)
        print('Admin user created.')

    db.session.commit()
