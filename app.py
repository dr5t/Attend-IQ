from flask import Flask, render_template, redirect, url_for
from flask_login import LoginManager
from models import db, User, Student, LocationSettings
from config import SENDER_EMAIL
import os
from dotenv import load_dotenv

load_dotenv()


def create_app():
    app = Flask(__name__)
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'default_dev_secret_key')
    
    basedir = os.path.abspath(os.path.dirname(__file__))
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL') or \
        'sqlite:///' + os.path.join(basedir, 'database.db')
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    db.init_app(app)
    
    login_manager = LoginManager()
    login_manager.login_view = 'auth.login'
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        if user_id.startswith('u_'):
            return User.query.get(int(user_id.split('_')[1]))
        elif user_id.startswith('s_'):
            return Student.query.get(int(user_id.split('_')[1]))
        return None
    from routes.auth import auth_bp
    from routes.admin import admin_bp
    from routes.staff import staff_bp
    from routes.video_feed import video_bp
    from routes.student import student_bp
    from routes.smart_login import smart_login_bp
    from routes.analytics import analytics_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(staff_bp, url_prefix='/staff')
    app.register_blueprint(student_bp, url_prefix='/student')
    app.register_blueprint(smart_login_bp) # API routes
    app.register_blueprint(analytics_bp, url_prefix='/analytics')
    app.register_blueprint(video_bp)

    @app.route('/')
    def index():
        return render_template('index.html')

    @app.context_processor
    def inject_system_settings():
        from models import SystemSettings
        try:
            settings = SystemSettings.query.first()
            if not settings:
                settings = SystemSettings()
                db.session.add(settings)
                db.session.commit()
            return dict(sys_settings=settings)
        except:
            return dict(sys_settings=None)

    return app

if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        db.create_all()
        
        from models import Role, Permission, User
        role_perms = {
            'Super Admin': ['all'],
            'IT Admin': ['system_config', 'view_users', 'view_logs'],
            'Department Admin': ['manage_department', 'view_students', 'view_logs'],
            'Faculty': ['view_students', 'manage_leaves'],
            'Proctor': ['monitor_batch']
        }
        for r_name, p_names in role_perms.items():
            role = Role.query.filter_by(name=r_name).first()
            if not role:
                role = Role(name=r_name)
                db.session.add(role)
                db.session.commit()
            
            for p_name in p_names:
                perm = Permission.query.filter_by(name=p_name).first()
                if not perm:
                    perm = Permission(name=p_name)
                    db.session.add(perm)
                    db.session.commit()
                if perm not in role.permissions:
                    role.permissions.append(perm)
        db.session.commit()

        for u in User.query.all():
            if u.role == 'admin': u.role = 'Super Admin'
            elif u.role == 'staff': u.role = 'Faculty'
        db.session.commit()
    try:
        from routes.smart_login import refresh_face_cache
        from utils.cloud_sync import start_auto_sync_daemon
        with app.app_context():
            print("[INFO] Initializing Face Cache on Startup...")
            refresh_face_cache()
            
            # Start background offline-sync loop
            start_auto_sync_daemon(app)
            
    except Exception as e:
        print(f"[WARNING] Failed to initialize startup operations: {e}")
    app.run(host='0.0.0.0', port=5001, debug=True, threaded=True, use_reloader=False)
