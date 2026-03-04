from .auth import auth_bp
from .admin import admin_bp
from .staff import staff_bp
from .student import student_bp
from .video_feed import video_bp
from .smart_login import smart_login_bp
from .analytics import analytics_bp

__all__ = [
    'auth_bp',
    'admin_bp',
    'staff_bp',
    'student_bp',
    'video_bp',
    'smart_login_bp',
    'analytics_bp'
]
