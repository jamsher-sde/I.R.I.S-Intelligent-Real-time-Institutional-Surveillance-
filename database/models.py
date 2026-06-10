"""
ClassGuard AI — Database Models
SQLAlchemy ORM models for all entities
"""

from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(200), unique=True, nullable=False)
    role = db.Column(db.String(20), nullable=False, default='faculty')  # admin, faculty, student
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'email': self.email,
            'role': self.role,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'is_active': self.is_active
        }


class ClassRoom(db.Model):
    __tablename__ = 'classrooms'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    room_number = db.Column(db.String(50))
    schedule = db.Column(db.String(200))
    faculty_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    faculty = db.relationship('User', backref='classes')
    students = db.relationship('Student', backref='classroom', lazy=True)
    sessions = db.relationship('Session', backref='classroom', lazy=True)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'room_number': self.room_number,
            'schedule': self.schedule,
            'faculty_id': self.faculty_id,
            'faculty_name': self.faculty.name if self.faculty else None,
            'student_count': len(self.students),
        }


class Student(db.Model):
    __tablename__ = 'students'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    roll_number = db.Column(db.String(50), unique=True)
    email = db.Column(db.String(200))
    class_id = db.Column(db.Integer, db.ForeignKey('classrooms.id'))
    face_encoding = db.Column(db.Text)       # JSON-serialised numpy array
    face_image_path = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    violations = db.relationship('Violation', backref='student', lazy=True)
    attention_logs = db.relationship('AttentionLog', backref='student', lazy=True)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'roll_number': self.roll_number,
            'email': self.email,
            'class_id': self.class_id,
            'has_face': bool(self.face_encoding),
            'face_image_path': self.face_image_path,
        }


class Session(db.Model):
    __tablename__ = 'sessions'
    id = db.Column(db.Integer, primary_key=True)
    class_id = db.Column(db.Integer, db.ForeignKey('classrooms.id'))
    faculty_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    start_time = db.Column(db.DateTime, nullable=False)
    end_time = db.Column(db.DateTime)
    is_active = db.Column(db.Boolean, default=False)
    student_count = db.Column(db.Integer, default=0)
    notes = db.Column(db.Text)

    violations = db.relationship('Violation', backref='session', lazy=True)
    attention_logs = db.relationship('AttentionLog', backref='session', lazy=True)
    alerts = db.relationship('Alert', backref='session', lazy=True)

    @property
    def duration_seconds(self):
        if self.end_time:
            return int((self.end_time - self.start_time).total_seconds())
        return int((datetime.utcnow() - self.start_time).total_seconds())

    @property
    def avg_attention(self):
        if not self.attention_logs:
            return 0
        return round(sum(l.score for l in self.attention_logs) / len(self.attention_logs), 1)

    def to_dict(self):
        return {
            'id': self.id,
            'class_id': self.class_id,
            'class_name': self.classroom.name if self.classroom else None,
            'faculty_id': self.faculty_id,
            'start_time': self.start_time.isoformat() if self.start_time else None,
            'end_time': self.end_time.isoformat() if self.end_time else None,
            'is_active': self.is_active,
            'student_count': self.student_count,
            'duration_seconds': self.duration_seconds,
            'avg_attention': self.avg_attention,
            'total_violations': len(self.violations),
        }


class Violation(db.Model):
    __tablename__ = 'violations'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('students.id'), nullable=True)
    session_id = db.Column(db.Integer, db.ForeignKey('sessions.id'), nullable=False)
    violation_type = db.Column(db.String(100), nullable=False)
    # phone_use, sleeping, talking, distraction, unknown_person, head_down, eyes_closed
    severity = db.Column(db.String(20), default='low')   # low, medium, high
    confidence = db.Column(db.Float, default=0.0)
    evidence_image_path = db.Column(db.String(500))
    frame_path = db.Column(db.String(500))   # path to saved frame evidence
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'student_id': self.student_id,
            'student_name': self.student.name if self.student else 'Unknown',
            'session_id': self.session_id,
            'violation_type': self.violation_type,
            'severity': self.severity,
            'confidence': round(self.confidence, 3),
            'evidence_image_path': self.evidence_image_path,
            'timestamp': self.timestamp.isoformat(),
        }


class AttentionLog(db.Model):
    __tablename__ = 'attention_logs'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('students.id'), nullable=True)
    session_id = db.Column(db.Integer, db.ForeignKey('sessions.id'), nullable=False)
    score = db.Column(db.Float, nullable=False)             # 0-100
    head_pose_score = db.Column(db.Float, default=0.0)
    eye_gaze_score = db.Column(db.Float, default=0.0)
    posture_score = db.Column(db.Float, default=0.0)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'student_id': self.student_id,
            'session_id': self.session_id,
            'score': self.score,
            'head_pose_score': self.head_pose_score,
            'eye_gaze_score': self.eye_gaze_score,
            'posture_score': self.posture_score,
            'timestamp': self.timestamp.isoformat(),
        }


class Alert(db.Model):
    __tablename__ = 'alerts'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey('sessions.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('students.id'), nullable=True)
    message = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), default='low')   # low, medium, high
    alert_type = db.Column(db.String(100))               # violation_repeat, attention_drop, unknown_person
    is_read = db.Column(db.Boolean, default=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    student = db.relationship('Student', backref='alerts')

    def to_dict(self):
        return {
            'id': self.id,
            'session_id': self.session_id,
            'student_id': self.student_id,
            'student_name': self.student.name if self.student else None,
            'message': self.message,
            'priority': self.priority,
            'alert_type': self.alert_type,
            'is_read': self.is_read,
            'timestamp': self.timestamp.isoformat(),
        }
