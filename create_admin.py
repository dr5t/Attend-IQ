import os
from werkzeug.security import generate_password_hash
from app import create_app
from models import db, User

app = create_app()

with app.app_context():
    db.create_all()
    if not User.query.filter_by(username='ADMIN107').first():
        hashed_pw = generate_password_hash('harshu107')
        admin = User(username='admin', password_hash=hashed_pw, role='admin')
        db.session.add(admin)
        db.session.commit()
        print("Admin user created.")
    else:
        print("Admin verified.")
