from typing import Any, TYPE_CHECKING
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime

db = SQLAlchemy()

if TYPE_CHECKING:
    class BaseModel:
        query: Any

        def __init__(self, **kwargs: Any) -> None: ...
else:
    BaseModel = db.Model

role_permissions = db.Table('role_permissions',
    db.Column('role_id', db.Integer, db.ForeignKey('role.id'), primary_key=True),
    db.Column('permission_id', db.Integer, db.ForeignKey('permission.id'), primary_key=True)
)

class Role(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    permissions = db.relationship('Permission', secondary=role_permissions, lazy='subquery',
        backref=db.backref('roles', lazy=True))

class Permission(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)

class User(UserMixin, BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(150), nullable=False)
    role = db.Column(db.String(50), nullable=False) 
    full_name = db.Column(db.String(150))
    email = db.Column(db.String(254), unique=True)
    employee_id = db.Column(db.String(80), unique=True)
    department = db.Column(db.String(100))
    designation = db.Column(db.String(50))
    face_encoding_path = db.Column(db.String(255))
    face_embedding = db.Column(db.LargeBinary)
    registration_method = db.Column(db.String(30))
    registered_at = db.Column(db.DateTime)
    account_status = db.Column(db.String(20), nullable=False, default='active')
    biometric_consent = db.Column(db.Boolean, nullable=False, default=False)
    requires_reenrollment = db.Column(db.Boolean, default=False)

    def get_id(self):
        return f"u_{self.id}"

    @property
    def display_name(self):
        return self.full_name or self.username

    def has_permission(self, perm_name):
        if self.role == 'Super Admin':
            return True
            
        role_record = Role.query.filter_by(name=self.role).first()
        if not role_record: return False
        
        for p in role_record.permissions:
            if p.name == perm_name: return True
        return False

class StaffRegistrationRequest(BaseModel):
    __tablename__ = 'staff_registration_request'

    id = db.Column(db.Integer, primary_key=True)
    request_code = db.Column(db.String(36), unique=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), unique=True, nullable=False)
    status = db.Column(db.String(30), nullable=False, default='pending', index=True)
    submitted_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    reviewed_by_admin_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
    reviewed_at = db.Column(db.DateTime)
    rejection_reason = db.Column(db.Text)
    correction_message = db.Column(db.Text)
    user = db.relationship('User', foreign_keys=[user_id], backref=db.backref('staff_registration_request', uselist=False, cascade='all, delete-orphan'))
    reviewer = db.relationship('User', foreign_keys=[reviewed_by_admin_id])

class Student(BaseModel, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    erp_id = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(150), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150))
    face_encoding_path = db.Column(db.String(255))
    requires_reenrollment = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    department = db.Column(db.String(100))
    parent_name = db.Column(db.String(150))
    mobile_number = db.Column(db.String(20))
    address = db.Column(db.String(255))
    
    def get_id(self):
        return f"s_{self.id}"

    @property
    def display_name(self):
        return self.name

class AccessLog(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    student_name = db.Column(db.String(150)) 
    role = db.Column(db.String(50)) 
    status = db.Column(db.String(50)) 
    snapshot_path = db.Column(db.String(255)) 
    entry_type = db.Column(db.String(10), default='IN') 
    attendance_flags = db.Column(db.String(255), default='') 
    subject = db.Column(db.String(150))
    faculty = db.Column(db.String(150))
    room = db.Column(db.String(100))
    synced_to_cloud = db.Column(db.Boolean, default=False)

class ClassSchedule(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    department = db.Column(db.String(100), nullable=False)
    subject = db.Column(db.String(150), nullable=False)
    faculty = db.Column(db.String(150), nullable=False)
    room = db.Column(db.String(100), nullable=False)
    day_of_week = db.Column(db.Integer, nullable=False) 
    start_time = db.Column(db.String(20), nullable=False) 
    end_time = db.Column(db.String(20), nullable=False) 

class AuditLog(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    user_name = db.Column(db.String(150), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    action = db.Column(db.String(150), nullable=False)
    details = db.Column(db.Text)

class Leave(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    start_date = db.Column(db.String(20), nullable=False)
    end_date = db.Column(db.String(20), nullable=False)
    reason = db.Column(db.String(255))
    status = db.Column(db.String(20), default='Pending')
    
    student = db.relationship('Student', backref=db.backref('leaves', lazy=True, cascade="all, delete-orphan"))

class Notification(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    is_read = db.Column(db.Boolean, default=False)
    sender_role = db.Column(db.String(50), default='System')

    student = db.relationship('Student', backref=db.backref('notifications', lazy=True, cascade="all, delete-orphan"))

class LocationSettings(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    radius = db.Column(db.Float, nullable=False, default=100.0)

class GeofenceZone(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    zone_type = db.Column(db.String(50), default="Classroom")
    coordinates_json = db.Column(db.Text, nullable=False)

class DepartmentRule(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    department_name = db.Column(db.String(100), unique=True, nullable=False)
    late_time = db.Column(db.String(20), default='09:15')
    early_exit_time = db.Column(db.String(20), default='16:00')
    min_attendance_percent = db.Column(db.Float, default=75.0)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    radius = db.Column(db.Float, default=200.0)

class SystemSettings(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    emergency_mode = db.Column(db.Boolean, default=False)
    emergency_message = db.Column(db.String(500), default="EMERGENCY: Please follow emergency protocols immediately.")

class FaceAccuracyLog(BaseModel):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    user_type = db.Column(db.String(50)) #
    user_name = db.Column(db.String(150))
    euclidean_distance = db.Column(db.Float)
    lighting_condition = db.Column(db.String(50))
    camera_used = db.Column(db.String(100), default='Default')
