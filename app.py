"""
ClassGuard AI — Classroom Discipline Monitoring System
Main Flask application with REST API + WebSocket support
"""

import os
import json
import threading
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, redirect, url_for, session, send_file
from flask_socketio import SocketIO, emit
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

from database.models import db, User, Student, Session as ClassSession, Violation, AttentionLog, Alert, ClassRoom
from utils.alerts import AlertEngine
from utils.recommendations import RecommendationEngine
from utils.report_generator import ReportGenerator
from monitor.monitor import MonitorEngine

try:
    import face_recognition
    FACE_RECOG_AVAILABLE = True
except Exception:
    FACE_RECOG_AVAILABLE = False

# ---------------------------------------------------------------------------
# App Setup
# ---------------------------------------------------------------------------

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'classguard-secret-2024-iris')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'DATABASE_URL', f"sqlite:///{os.path.join(os.path.dirname(__file__), 'database', 'db.sqlite3')}"
)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(__file__), 'static', 'assets', 'faces')
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db.init_app(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

alert_engine = AlertEngine()
rec_engine = RecommendationEngine()
report_gen = ReportGenerator()
monitor = MonitorEngine(socketio)

# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if 'user_id' not in session:
                return redirect(url_for('login'))
            user = User.query.get(session['user_id'])
            if not user or user.role not in roles:
                return jsonify({'error': 'Forbidden'}), 403
            return f(*args, **kwargs)
        return decorated
    return decorator

# ---------------------------------------------------------------------------
# Page Routes
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, password):
            session['user_id'] = user.id
            session['user_name'] = user.name
            session['user_role'] = user.role
            return redirect(url_for('dashboard'))
        error = 'Invalid credentials. Please try again.'
    return render_template('login.html', error=error)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    user = User.query.get(session['user_id'])
    classes = ClassRoom.query.all()
    return render_template('dashboard.html', user=user, classes=classes)

@app.route('/reports')
@login_required
def reports():
    user = User.query.get(session['user_id'])
    sessions = ClassSession.query.order_by(ClassSession.start_time.desc()).limit(20).all()
    return render_template('reports.html', user=user, sessions=sessions)

# ---------------------------------------------------------------------------
# API — Auth
# ---------------------------------------------------------------------------

@app.route('/api/auth/register', methods=['POST'])
def api_register():
    data = request.get_json()
    if User.query.filter_by(email=data['email']).first():
        return jsonify({'error': 'Email already registered'}), 400
    user = User(
        name=data['name'],
        email=data['email'],
        role=data.get('role', 'faculty'),
        password_hash=generate_password_hash(data['password'])
    )
    db.session.add(user)
    db.session.commit()
    return jsonify({'message': 'User created', 'id': user.id}), 201

@app.route('/api/auth/me')
@login_required
def api_me():
    user = User.query.get(session['user_id'])
    return jsonify(user.to_dict())

# ---------------------------------------------------------------------------
# API — Dashboard Stats
# ---------------------------------------------------------------------------

@app.route('/api/dashboard/stats')
@login_required
def api_dashboard_stats():
    active_session = ClassSession.query.filter_by(is_active=True).first()
    if not active_session:
        return jsonify({'session_active': False})

    now = datetime.utcnow()
    one_hour_ago = now - timedelta(hours=1)

    attn_logs = AttentionLog.query.filter(
        AttentionLog.session_id == active_session.id,
        AttentionLog.timestamp >= one_hour_ago
    ).all()
    avg_attn = round(sum(l.score for l in attn_logs) / len(attn_logs), 1) if attn_logs else 0

    active_violations = Violation.query.filter(
        Violation.session_id == active_session.id,
        Violation.timestamp >= one_hour_ago
    ).count()

    unread_alerts = Alert.query.filter_by(session_id=active_session.id, is_read=False).count()
    duration_secs = int((now - active_session.start_time).total_seconds())

    return jsonify({
        'session_active': True,
        'session_id': active_session.id,
        'duration_seconds': duration_secs,
        'avg_attention': avg_attn,
        'active_violations': active_violations,
        'unread_alerts': unread_alerts,
        'student_count': active_session.student_count or 0
    })

@app.route('/api/dashboard/attention_trend')
@login_required
def api_attention_trend():
    session_id = request.args.get('session_id')
    minutes = int(request.args.get('minutes', 60))
    cutoff = datetime.utcnow() - timedelta(minutes=minutes)
    logs = AttentionLog.query.filter(
        AttentionLog.session_id == session_id,
        AttentionLog.timestamp >= cutoff
    ).order_by(AttentionLog.timestamp).all()
    buckets = {}
    for log in logs:
        key = log.timestamp.strftime('%H:%M')
        if key not in buckets:
            buckets[key] = []
        buckets[key].append(log.score)
    labels = sorted(buckets.keys())
    data = [round(sum(buckets[k]) / len(buckets[k]), 1) for k in labels]
    return jsonify({'labels': labels, 'data': data})

@app.route('/api/dashboard/violations_trend')
@login_required
def api_violations_trend():
    session_id = request.args.get('session_id')
    minutes = int(request.args.get('minutes', 60))
    cutoff = datetime.utcnow() - timedelta(minutes=minutes)
    violations = Violation.query.filter(
        Violation.session_id == session_id,
        Violation.timestamp >= cutoff
    ).order_by(Violation.timestamp).all()
    buckets = {}
    for v in violations:
        key = v.timestamp.strftime('%H:%M')
        buckets[key] = buckets.get(key, 0) + 1
    labels = sorted(buckets.keys())
    data = [buckets[k] for k in labels]
    return jsonify({'labels': labels, 'data': data})

@app.route('/api/dashboard/violation_types')
@login_required
def api_violation_types():
    session_id = request.args.get('session_id')
    violations = Violation.query.filter_by(session_id=session_id).all()
    counts = {}
    for v in violations:
        counts[v.violation_type] = counts.get(v.violation_type, 0) + 1
    return jsonify(counts)

@app.route('/api/dashboard/heatmap')
@login_required
def api_heatmap():
    days_back = int(request.args.get('days', 7))
    cutoff = datetime.utcnow() - timedelta(days=days_back)
    violations = Violation.query.filter(Violation.timestamp >= cutoff).all()
    grid = {}
    for v in violations:
        day = v.timestamp.strftime('%a')
        hour = v.timestamp.strftime('%H')
        key = f"{day}_{hour}"
        grid[key] = grid.get(key, 0) + 1
    return jsonify(grid)

# ---------------------------------------------------------------------------
# API — Sessions
# ---------------------------------------------------------------------------

# (session/start route replaced by v2 below)

@app.route('/api/sessions/stop', methods=['POST'])
@login_required
def api_stop_session():
    monitor.stop()
    active = ClassSession.query.filter_by(is_active=True).first()
    if active:
        active.is_active = False
        active.end_time = datetime.utcnow()
        db.session.commit()
        socketio.emit('session_stopped', {'session_id': active.id})
        return jsonify({'message': 'Session stopped', 'session_id': active.id})
    return jsonify({'message': 'No active session'}), 404

@app.route('/api/sessions')
@login_required
def api_sessions():
    sessions = ClassSession.query.order_by(ClassSession.start_time.desc()).limit(50).all()
    return jsonify([s.to_dict() for s in sessions])

# ---------------------------------------------------------------------------
# API — Students
# ---------------------------------------------------------------------------

@app.route('/api/students', methods=['GET'])
@login_required
def api_students():
    students = Student.query.all()
    return jsonify([s.to_dict() for s in students])

@app.route('/api/students', methods=['POST'])
@login_required
def api_create_student():
    data = request.get_json()
    student = Student(
        name=data['name'],
        roll_number=data.get('roll_number', ''),
        class_id=data.get('class_id'),
        email=data.get('email', '')
    )
    db.session.add(student)
    db.session.commit()
    return jsonify(student.to_dict()), 201

@app.route('/api/students/leaderboard')
@login_required
def api_leaderboard():
    days = int(request.args.get('days', 7))
    cutoff = datetime.utcnow() - timedelta(days=days)
    students = Student.query.all()
    result = []
    for s in students:
        logs = AttentionLog.query.filter(
            AttentionLog.student_id == s.id,
            AttentionLog.timestamp >= cutoff
        ).all()
        violations = Violation.query.filter(
            Violation.student_id == s.id,
            Violation.timestamp >= cutoff
        ).count()
        avg = round(sum(l.score for l in logs) / len(logs), 1) if logs else 0
        result.append({
            'student': s.to_dict(),
            'avg_attention': avg,
            'violations': violations,
            'discipline_score': max(0, round(avg - violations * 5, 1))
        })
    result.sort(key=lambda x: x['discipline_score'], reverse=True)
    return jsonify(result)

# ---------------------------------------------------------------------------
# API — Violations
# ---------------------------------------------------------------------------

@app.route('/api/violations', methods=['GET'])
@login_required
def api_violations():
    session_id = request.args.get('session_id')
    limit = int(request.args.get('limit', 50))
    q = Violation.query
    if session_id:
        q = q.filter_by(session_id=session_id)
    violations = q.order_by(Violation.timestamp.desc()).limit(limit).all()
    return jsonify([v.to_dict() for v in violations])

@app.route('/api/violations', methods=['POST'])
def api_log_violation():
    data = request.get_json()
    v = Violation(
        student_id=data.get('student_id'),
        session_id=data['session_id'],
        violation_type=data['type'],
        severity=data.get('severity', 'low'),
        confidence=data.get('confidence', 0.0),
        evidence_image_path=data.get('evidence_image_path'),
        timestamp=datetime.utcnow()
    )
    db.session.add(v)
    db.session.commit()
    alert_engine.check_and_alert(v, socketio, db)
    return jsonify({'id': v.id}), 201

# ---------------------------------------------------------------------------
# API — Alerts
# ---------------------------------------------------------------------------

@app.route('/api/alerts', methods=['GET'])
@login_required
def api_alerts():
    session_id = request.args.get('session_id')
    unread_only = request.args.get('unread') == '1'
    q = Alert.query
    if session_id:
        q = q.filter_by(session_id=session_id)
    if unread_only:
        q = q.filter_by(is_read=False)
    alerts = q.order_by(Alert.timestamp.desc()).limit(50).all()
    return jsonify([a.to_dict() for a in alerts])

@app.route('/api/alerts/<int:alert_id>/read', methods=['POST'])
@login_required
def api_mark_alert_read(alert_id):
    alert = Alert.query.get_or_404(alert_id)
    alert.is_read = True
    db.session.commit()
    return jsonify({'message': 'Marked as read'})

@app.route('/api/alerts/read_all', methods=['POST'])
@login_required
def api_mark_all_read():
    Alert.query.filter_by(is_read=False).update({'is_read': True})
    db.session.commit()
    return jsonify({'message': 'All alerts marked as read'})

# ---------------------------------------------------------------------------
# API — Recommendations
# ---------------------------------------------------------------------------

@app.route('/api/recommendations')
@login_required
def api_recommendations():
    session_id = request.args.get('session_id')
    if not session_id:
        active = ClassSession.query.filter_by(is_active=True).first()
        session_id = active.id if active else None
    if not session_id:
        return jsonify([])
    recs = rec_engine.generate(session_id, db)
    return jsonify(recs)

# ---------------------------------------------------------------------------
# API — Classes
# ---------------------------------------------------------------------------

@app.route('/api/classes', methods=['GET'])
@login_required
def api_classes():
    classes = ClassRoom.query.all()
    return jsonify([c.to_dict() for c in classes])

@app.route('/api/classes', methods=['POST'])
@login_required
def api_create_class():
    data = request.get_json()
    cls = ClassRoom(
        name=data['name'],
        room_number=data.get('room_number', ''),
        schedule=data.get('schedule', ''),
        faculty_id=session['user_id']
    )
    db.session.add(cls)
    db.session.commit()
    return jsonify(cls.to_dict()), 201

# ---------------------------------------------------------------------------
# API — Reports
# ---------------------------------------------------------------------------

@app.route('/api/reports/session/<int:session_id>/pdf')
@login_required
def api_session_report_pdf(session_id):
    sess = ClassSession.query.get_or_404(session_id)
    path = report_gen.generate_session_pdf(sess, db)
    return send_file(path, as_attachment=True, download_name=f'session_{session_id}_report.pdf')

@app.route('/api/reports/student/<int:student_id>/pdf')
@login_required
def api_student_report_pdf(student_id):
    student = Student.query.get_or_404(student_id)
    path = report_gen.generate_student_pdf(student, db)
    return send_file(path, as_attachment=True, download_name=f'student_{student_id}_report.pdf')

@app.route('/api/reports/weekly/pdf')
@login_required
def api_weekly_report_pdf():
    path = report_gen.generate_weekly_pdf(db)
    return send_file(path, as_attachment=True, download_name='weekly_report.pdf')

# ---------------------------------------------------------------------------
# API — Attention Logs (internal)
# ---------------------------------------------------------------------------

@app.route('/api/attention', methods=['POST'])
def api_log_attention():
    data = request.get_json()
    log = AttentionLog(
        student_id=data.get('student_id'),
        session_id=data['session_id'],
        score=data['score'],
        head_pose_score=data.get('head_pose', 0),
        eye_gaze_score=data.get('eye_gaze', 0),
        posture_score=data.get('posture', 0),
        timestamp=datetime.utcnow()
    )
    db.session.add(log)
    db.session.commit()
    return jsonify({'id': log.id}), 201

# ---------------------------------------------------------------------------
# SocketIO Events
# ---------------------------------------------------------------------------

@socketio.on('connect')
def on_connect():
    print(f'Client connected: {request.sid}')
    emit('connected', {'status': 'ok'})

@socketio.on('disconnect')
def on_disconnect():
    print(f'Client disconnected: {request.sid}')

@socketio.on('request_stats')
def on_request_stats(data):
    active = ClassSession.query.filter_by(is_active=True).first()
    if active:
        emit('live_stats', {
            'session_id': active.id,
            'attention': monitor.current_attention,
            'violations_this_hour': monitor.violations_this_hour,
            'student_count': monitor.student_count
        })

# ---------------------------------------------------------------------------
# DB Init & #
# ---------------------------------------------------------------------------

def seed_demo_data():
    if User.query.count() > 0:
        return
    admin = User(name='Admin', email='admin@classguard.ai', role='admin',
                 password_hash=generate_password_hash('admin123'))
    faculty = User(name='Prof. Praveen Kumar', email='faculty@classguard.ai', role='faculty',
                   password_hash=generate_password_hash('faculty123'))
    db.session.add_all([admin, faculty])
    db.session.flush()
    cls1 = ClassRoom(name='CS-301: Data Structures', room_number='204',
                     schedule='Mon/Wed 10:00', faculty_id=faculty.id)
    cls2 = ClassRoom(name='CS-202: Algorithms', room_number='101',
                     schedule='Tue/Thu 14:00', faculty_id=faculty.id)
    db.session.add_all([cls1, cls2])
    db.session.flush()
    student_names = [
        ('Ravi Shankar', 'CS21001'), ('Priya Mehta', 'CS21002'),
        ('Arjun Kumar', 'CS21003'), ('Sara Nair', 'CS21004'),
        ('Dev Verma', 'CS21005'), ('Meera Rao', 'CS21006'),
        ('Karan Patel', 'CS21007'), ('Ananya Tiwari', 'CS21008'),
        ('Suresh Babu', 'CS21009'), ('Divya Lal', 'CS21010'),
    ]
    for name, roll in student_names:
        s = Student(name=name, roll_number=roll, class_id=cls1.id,
                    email=f"{roll.lower()}@student.classguard.ai")
        db.session.add(s)
    db.session.commit()
    print('[Seed] Demo data created. Login: faculty@classguard.ai / faculty123') 



# ---------------------------------------------------------------------------
# API — Camera configuration (IP Webcam / RTSP / local)
# ---------------------------------------------------------------------------

@app.route('/api/camera/test', methods=['POST'])
@login_required
def api_test_camera():
    """
    Test camera. For IP/RTSP we just trust the URL and return ok=True
    so the user can proceed. OpenCV will handle the actual connection
    when monitoring starts. No outbound HTTP checks — just validate format.
    """
    data         = request.get_json() or {}
    camera_type  = data.get('type', 'local')
    camera_url   = (data.get('url', '') or '').strip()
    camera_index = int(data.get('index', 0))

    # Simulation — always ok
    if camera_type == 'sim':
        return jsonify({'ok': True, 'message': 'Simulation mode ready — no camera needed', 'stream_url': ''})

    # IP Webcam — validate format, trust the URL, let OpenCV connect when session starts
    if camera_type == 'ip':
        if not camera_url:
            return jsonify({'ok': False, 'message': 'Please enter the IP Webcam URL shown on your phone screen'})
        url = camera_url.strip().rstrip('/')
        if not url.startswith('http'):
            url = 'http://' + url
        stream_url = url + '/video'
        return jsonify({
            'ok': True,
            'message': f'IP Webcam URL accepted: {stream_url} — click Save & Start Monitoring to connect',
            'stream_url': stream_url
        })

    # RTSP — validate format only
    if camera_type == 'rtsp':
        if not camera_url:
            return jsonify({'ok': False, 'message': 'Please enter the RTSP URL'})
        if not camera_url.startswith('rtsp://'):
            return jsonify({'ok': False, 'message': 'RTSP URL must start with rtsp://'})
        return jsonify({
            'ok': True,
            'message': f'RTSP URL accepted — will connect when monitoring starts',
            'stream_url': camera_url
        })

    # Local webcam — quick cv2 check (non-blocking, local only)
    try:
        import cv2
        cap = cv2.VideoCapture(camera_index)
        opened = cap.isOpened()
        if opened:
            ret, _ = cap.read()
            cap.release()
            if ret:
                return jsonify({'ok': True, 'message': f'Webcam #{camera_index} is ready', 'stream_url': ''})
        return jsonify({'ok': True, 'message': f'Webcam #{camera_index} detected — will confirm on Start Monitoring', 'stream_url': ''})
    except Exception as e:
        return jsonify({'ok': True, 'message': f'Will attempt webcam #{camera_index} when monitoring starts', 'stream_url': ''})


@app.route('/api/sessions/start', methods=['POST'])
@login_required
def api_start_session_v2():
    """Override start with camera config support."""
    data = request.get_json()

    # End any active session first
    active = ClassSession.query.filter_by(is_active=True).first()
    if active:
        monitor.stop()
        active.is_active = False
        active.end_time  = datetime.utcnow()
        db.session.commit()

    sess = ClassSession(
        class_id=data.get('class_id'),
        faculty_id=session['user_id'],
        start_time=datetime.utcnow(),
        is_active=True,
        student_count=data.get('student_count', 0)
    )
    db.session.add(sess)
    db.session.commit()

    # Load known faces into monitor
    students = Student.query.filter(Student.face_encoding != None).all()
    monitor.load_known_faces(students)

    camera_type  = data.get('camera_type', 'local')
    camera_url   = data.get('camera_url', '')
    camera_index = int(data.get('camera_index', 0))

    thread = threading.Thread(
        target=monitor.start,
        kwargs=dict(
            session_id   = sess.id,
            privacy_mode = data.get('privacy_mode', False),
            camera_type  = camera_type,
            camera_url   = camera_url,
            camera_index = camera_index,
        ),
        daemon=True
    )
    thread.start()

    socketio.emit('session_started', {'session_id': sess.id})
    return jsonify({
        'session_id': sess.id,
        'camera_type': camera_type,
        'message': f'Monitoring started ({camera_type})'
    })


# ---------------------------------------------------------------------------
# API — Face enrollment
# ---------------------------------------------------------------------------

@app.route('/api/students/<int:student_id>/enroll_face', methods=['POST'])
@login_required
def api_enroll_face(student_id):
    """
    Enroll a student's face.
    Accepts multipart/form-data with field 'photo' (JPEG/PNG file).
    Computes a 128-dim face encoding and stores it in the DB.
    """
    if not FACE_RECOG_AVAILABLE:
        return jsonify({'error': 'face_recognition library not installed'}), 501

    if 'photo' not in request.files:
        return jsonify({'error': 'No photo uploaded'}), 400

    student = Student.query.get_or_404(student_id)
    file    = request.files['photo']

    # Save photo to disk
    import os
    from werkzeug.utils import secure_filename
    filename = secure_filename(f'student_{student_id}.jpg')
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(save_path)

    # Compute face encoding
    try:
        import face_recognition, numpy as np
        img = face_recognition.load_image_file(save_path)
        locs = face_recognition.face_locations(img, model='hog')
        if not locs:
            return jsonify({'error': 'No face detected in the photo. Please use a clear frontal face image.'}), 422
        if len(locs) > 1:
            return jsonify({'error': f'{len(locs)} faces detected. Please upload a photo with exactly one face.'}), 422

        encodings = face_recognition.face_encodings(img, locs)
        encoding  = encodings[0]

        student.face_encoding   = json.dumps(encoding.tolist())
        student.face_image_path = f'/static/assets/faces/{filename}'
        db.session.commit()

        # Reload into monitor
        all_students = Student.query.filter(Student.face_encoding != None).all()
        monitor.load_known_faces(all_students)

        return jsonify({'message': f'Face enrolled for {student.name}', 'student_id': student_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/students/<int:student_id>/enroll_face', methods=['DELETE'])
@login_required
def api_delete_face(student_id):
    """Remove a student's face encoding."""
    student = Student.query.get_or_404(student_id)
    student.face_encoding   = None
    student.face_image_path = None
    db.session.commit()
    return jsonify({'message': 'Face encoding removed'})


# Serve service worker from root scope (required for PWA)
@app.route('/sw.js')
def service_worker():
    return app.send_static_file('sw.js'), 200, {'Content-Type': 'application/javascript'}

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        seed_demo_data()
    socketio.run(app, debug=True, host='0.0.0.0', port=5000, allow_unsafe_werkzeug=True)

