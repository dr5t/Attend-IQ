from flask import Flask, render_template, session
from flask_login import LoginManager, current_user, logout_user
from models import db, User, Student, Role, Permission
import os
import secrets
from dotenv import load_dotenv

load_dotenv()


def create_app():
    app = Flask(__name__)
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['SESSION_COOKIE_SECURE'] = os.environ.get('SESSION_COOKIE_SECURE', '0') == '1'
    
    basedir = os.path.abspath(os.path.dirname(__file__))
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL') or \
        'sqlite:///' + os.path.join(basedir, 'database.db')
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    db.init_app(app)
    
    login_manager = LoginManager()
    login_manager.login_view = 'auth.login'
    login_manager.init_app(app)

    @app.before_request
    def reject_inactive_accounts():
        if current_user.is_authenticated and hasattr(current_user, 'account_status') and current_user.account_status not in ('active', 'approved'):
            logout_user()
            session.clear()

    @app.context_processor
    def inject_csrf_token():
        if '_csrf_token' not in session:
            session['_csrf_token'] = secrets.token_urlsafe(32)
        return {'csrf_token': session['_csrf_token']}

    @login_manager.user_loader
    def load_user(user_id):
        if user_id.startswith('u_'):
            return db.session.get(User, int(user_id.split('_')[1]))
        elif user_id.startswith('s_'):
            return db.session.get(Student, int(user_id.split('_')[1]))
        return None
    from routes import auth_bp, admin_bp, staff_bp, video_bp, student_bp, smart_login_bp, analytics_bp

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
        except Exception as e:
            print(f"[ERROR] Context processor failed: {e}")
            return dict(sys_settings=None)

    return app

if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        from migrate_schema import apply_schema_updates
        apply_schema_updates()
        db.create_all()
        
        
        role_perms = {
            'Super Admin': ['all'],
            'IT Admin': ['system_config', 'view_users', 'view_logs', 'manage_staff_requests'],
            'Department Admin': ['manage_department', 'view_students', 'view_logs', 'manage_staff_requests'],
            'Faculty': ['view_students', 'manage_leaves'],
            'Department Staff': ['view_students', 'manage_leaves'],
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
            
            start_auto_sync_daemon(app)
            
    except Exception as e:
        print(f"[WARNING] Failed to initialize startup operations: {e}")
    app.run(host='0.0.0.0', port=5001, debug=os.environ.get('FLASK_DEBUG') == '1', threaded=True, use_reloader=False)
