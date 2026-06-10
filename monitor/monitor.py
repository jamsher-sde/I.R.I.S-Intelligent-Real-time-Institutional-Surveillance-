"""
ClassGuard AI — Monitor Engine (Iris v2.4)
==========================================
Supports THREE camera sources:
  1. Laptop/USB webcam  (index 0, 1, 2 …)
  2. IP Webcam app      (Android/iOS — HTTP MJPEG stream)
  3. RTSP stream        (security cameras, NVRs)

AI pipeline:
  MediaPipe FaceMesh  → head pose (pitch/yaw via solvePnP) + eye EAR
  MediaPipe Pose      → shoulder slope + forward lean (posture)
  YOLOv8n             → phone / object detection
  face_recognition    → student identification from enrolled face encodings
"""

import cv2
import time
import json
import math
import threading
import traceback
import numpy as np
from datetime import datetime

# ── Optional heavy imports ──────────────────────────────────────────────────
try:
    import mediapipe as mp
    MP_AVAILABLE = True
except ImportError:
    MP_AVAILABLE = False
    print('[Monitor] mediapipe not installed — simulation mode')

try:
    import face_recognition
    FACE_RECOG_AVAILABLE = True
except ImportError:
    FACE_RECOG_AVAILABLE = False
    print('[Monitor] face_recognition not installed — student ID disabled')

try:
    from ultralytics import YOLO
    YOLO_AVAILABLE = True
except ImportError:
    YOLO_AVAILABLE = False
    print('[Monitor] ultralytics not installed — object detection disabled')

# ── Constants ───────────────────────────────────────────────────────────────
HEAD_YAW_THRESHOLD   = 30    # degrees left/right before penalising
HEAD_PITCH_THRESHOLD = 25    # degrees up/down before penalising
W_HEAD_POSE = 0.40
W_EYE_GAZE  = 0.30
W_POSTURE   = 0.30

# 6 stable FaceMesh landmarks used for head pose (nose, chin, eye corners, mouth)
FACE_6PTS = [1, 152, 263, 33, 287, 57]
MODEL_POINTS = np.array([
    (0.0,    0.0,    0.0),
    (0.0,  -330.0,  -65.0),
    (-225.0, 170.0, -135.0),
    (225.0,  170.0, -135.0),
    (-150.0,-150.0, -125.0),
    (150.0, -150.0, -125.0),
], dtype=np.float64)

# Eye landmark indices for EAR calculation
LEFT_EYE  = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33,  160, 158, 133, 153, 144]

# YOLO class IDs that count as violations
VIOLATION_OBJECTS = {
    67: ('phone_use',           'high'),
    73: ('laptop_distraction',  'medium'),
    76: ('book_distraction',    'low'),
}

# ── Camera source presets ───────────────────────────────────────────────────
# These are used by the Settings page / start-session API

CAMERA_PRESETS = {
    'webcam_0':    {'type': 'local',  'source': 0,   'label': 'Laptop webcam (default)'},
    'webcam_1':    {'type': 'local',  'source': 1,   'label': 'External USB webcam'},
    'ip_webcam':   {'type': 'ip',     'source': None, 'label': 'IP Webcam (Android/iOS app)'},
    'rtsp':        {'type': 'rtsp',   'source': None, 'label': 'RTSP security camera'},
    'simulation':  {'type': 'sim',    'source': None, 'label': 'Simulation mode (no camera)'},
}


class MonitorEngine:
    """
    Manages the background AI monitoring thread.
    Call monitor.start(session_id, camera_config) from a daemon thread.
    Call monitor.stop() to end the session.
    """

    def __init__(self, socketio):
        self.last_recognized_student_id = None
        self.last_recognized_student_name = None
        self.socketio = socketio
        self._running = False
        self._lock = threading.Lock()

        # Live state (read by Flask routes)
        self.current_attention    = 0.0
        self.violations_this_hour = 0
        self.student_count        = 0

        # Camera config (set at start)
        self._session_id   = None
        self._privacy_mode = False
        self._camera_type  = 'local'   # local | ip | rtsp | sim
        self._camera_url   = None      # IP/RTSP URL
        self._camera_index = 0         # local webcam index

        # Known face encodings loaded from DB
        self.known_encodings = []
        self.known_names     = []
        self.known_ids       = []

        # Violation cooldowns  key:(student_id, type) → unix timestamp
        self._cooldowns = {}

        # MediaPipe handles (created per-thread)
        if MP_AVAILABLE:
            self._mp_fm  = mp.solutions.face_mesh
            self._mp_pos = mp.solutions.pose

        # YOLO (load once — it's heavy)
        self.yolo = None
        if YOLO_AVAILABLE:
            try:
                self.yolo = YOLO('yolov8n.pt')
            except Exception as e:
                print(f'[Monitor] YOLO load failed: {e}')

    # ── Public API ──────────────────────────────────────────────────────────

    def start(self, session_id: int, privacy_mode: bool = False,
              camera_type: str = 'local', camera_url: str = None,
              camera_index: int = 0):
        """
        Called from a daemon thread by Flask.
        camera_type: 'local' | 'ip' | 'rtsp' | 'sim'
        camera_url:  required for 'ip' and 'rtsp'
        camera_index: 0,1,2 … for 'local'
        """
        with self._lock:
            if self._running:
                return
            self._running = True

        self._session_id   = session_id
        self._privacy_mode = privacy_mode
        self._camera_type  = camera_type
        self._camera_url   = camera_url
        self._camera_index = camera_index

        print(f'[Monitor] Session {session_id} | camera={camera_type} | url={camera_url} | idx={camera_index}')

        # Route to appropriate runner
        if camera_type == 'sim' or not MP_AVAILABLE:
            self._simulate(session_id)
        else:
            try:
                self._run_real(session_id, privacy_mode, camera_type, camera_url, camera_index)
            except Exception as e:
                print(f'[Monitor] Real camera error: {e}')
                traceback.print_exc()
                print('[Monitor] Falling back to simulation mode')
                self._simulate(session_id)
            finally:
                with self._lock:
                    self._running = False

    def stop(self):
        print('[Monitor] Stop requested')
        with self._lock:
            self._running = False

    def load_known_faces(self, students):
        """Loads face encodings from Student DB rows into memory."""
        self.known_encodings, self.known_names, self.known_ids = [], [], []
        for s in students:
            if s.face_encoding:
                try:
                    enc = np.array(json.loads(s.face_encoding))
                    self.known_encodings.append(enc)
                    self.known_names.append(s.name)
                    self.known_ids.append(s.id)
                except Exception:
                    pass
        print(f'[Monitor] {len(self.known_encodings)} face encodings loaded')

    # ── Camera opening ──────────────────────────────────────────────────────

    def _open_camera(self, camera_type: str, camera_url: str, camera_index: int):
        """
        Opens a VideoCapture from local webcam, IP Webcam app (MJPEG over HTTP), or RTSP.
        Tries multiple URL variants for IP Webcam to maximise compatibility.
        """
        if camera_type == 'ip' and camera_url:
            base = camera_url.strip()
            if not base.startswith('http'):
                base = 'http://' + base
            base = base.rstrip('/')

            # Try every known IP Webcam endpoint in order
            candidates = [
                base + '/video',          # standard MJPEG stream
                base + '/videofeed',      # some versions
                base + '/shot.jpg',       # single-frame fallback
                base,                     # raw base
            ]

            for url in candidates:
                print(f'[Monitor] Trying IP webcam URL: {url}')
                cap = cv2.VideoCapture(url)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                # Give it 3 seconds to connect
                import time as _time
                deadline = _time.time() + 3
                while _time.time() < deadline:
                    if cap.isOpened():
                        ret, frame = cap.read()
                        if ret and frame is not None:
                            print(f'[Monitor] ✅ Connected via: {url}')
                            return cap
                        break
                    _time.sleep(0.1)
                cap.release()
                print(f'[Monitor] ✗ Failed: {url}')

            # Last resort: return a cap pointed at /video and let _run_real handle failure gracefully
            print(f'[Monitor] All IP variants failed — returning base /video cap anyway')
            cap = cv2.VideoCapture(base + '/video')
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap

        elif camera_type == 'rtsp' and camera_url:
            print(f'[Monitor] Opening RTSP: {camera_url}')
            cap = cv2.VideoCapture(camera_url, cv2.CAP_FFMPEG)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap

        else:
            print(f'[Monitor] Opening local webcam #{camera_index}')
            cap = cv2.VideoCapture(camera_index)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 30)
            return cap

    # ── Real monitoring loop ────────────────────────────────────────────────

    def _run_real(self, session_id, privacy_mode, camera_type, camera_url, camera_index):
        cap = self._open_camera(camera_type, camera_url, camera_index)

        if not cap or not cap.isOpened():
            print(f'[Monitor] Could not open camera ({camera_type}) — falling back to simulation')
            self._simulate(session_id)
            return

        face_mesh = self._mp_fm.FaceMesh(
            max_num_faces=40,
            refine_landmarks=True,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5
        )
        pose_est = self._mp_pos.Pose(
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5
        )

        frame_count   = 0
        log_interval  = 30    # emit attention update every 30 frames
        face_interval = 90    # run face recognition every 90 frames (slow)
        yolo_interval = 15    # run YOLO every 15 frames

        import base64

        while self._running:
            ret, frame = cap.read()
            if not ret:
                print('[Monitor] Frame read failed — camera disconnected?')
                time.sleep(0.5)
                continue

            frame_count += 1
            h, w = frame.shape[:2]
            rgb  = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

            # ── Face mesh (head pose + eye gaze) ──
            fm_results = face_mesh.process(rgb)
            attn_scores = []

            if fm_results.multi_face_landmarks:
                self.student_count = len(fm_results.multi_face_landmarks)
                for face_lms in fm_results.multi_face_landmarks:
                    head = self._head_pose_score(face_lms, (h, w))
                    eye  = self._eye_ear_score(face_lms)
                    attn_scores.append({'head': head, 'eye': eye})
                    if privacy_mode:
                        self._blur_face(frame, face_lms, w, h)
            else:
                self.student_count = 0

            # ── Body posture ──
            pose_score = 100.0
            pose_res = pose_est.process(rgb)
            if pose_res.pose_landmarks:
                pose_score = self._posture_score(pose_res.pose_landmarks)

            # ── YOLO object detection ──
            if self.yolo and frame_count % yolo_interval == 0:
                self._detect_objects(frame, session_id)

            # ── Face recognition (expensive — run infrequently) ──
            if FACE_RECOG_AVAILABLE and self.known_encodings and frame_count % face_interval == 0:
                self._identify_faces(rgb, session_id)

            # ── Compute overall attention ──
            if attn_scores:
                avg_head = sum(s['head'] for s in attn_scores) / len(attn_scores)
                avg_eye  = sum(s['eye']  for s in attn_scores) / len(attn_scores)
                attention = round(min(100, max(0,
                    avg_head * W_HEAD_POSE +
                    avg_eye  * W_EYE_GAZE  +
                    pose_score * W_POSTURE
                )), 1)
            else:
                avg_head = avg_eye = 0.0
                attention = 0.0

            self.current_attention = attention

            # ── Emit attention update ──
            if frame_count % log_interval == 0:
                payload = {
                    'session_id':   session_id,
                    'attention':    attention,
                    'head_pose':    round(avg_head, 1),
                    'eye_gaze':     round(avg_eye, 1),
                    'posture':      round(pose_score, 1),
                    'student_count':self.student_count,
                    'timestamp':    datetime.utcnow().isoformat(),
                    'simulated':    False,
                }
                self.socketio.emit('attention_update', payload)
                self._post_attention_log(payload)

                if attention < 55 and self.student_count > 0:
                    self.socketio.emit('alert_triggered', {
                        'priority': 'medium',
                        'message': f'Group attention dropped to {attention}%',
                        'alert_type': 'attention_drop',
                        'timestamp': datetime.utcnow().isoformat(),
                    })

            # ── Stream JPEG frame to dashboard ──
            if frame_count % 6 == 0:
                _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 55])
                b64 = base64.b64encode(buf).decode('utf-8')
                self.socketio.emit('live_frame', {
                    'frame':         b64,
                    'student_count': self.student_count,
                    'attention':     attention,
                })

        cap.release()
        face_mesh.close()
        pose_est.close()
        print('[Monitor] Camera released, thread ending')

    # ── AI sub-components ───────────────────────────────────────────────────

    def _head_pose_score(self, face_landmarks, frame_shape) -> float:
        """
        Estimates head yaw (left/right) and pitch (up/down) using
        OpenCV solvePnP against 6 known 3D face model points.
        Returns 0–100 attention contribution.
        """
        h, w = frame_shape
        lms  = face_landmarks.landmark
        img_pts = np.array([[lms[i].x * w, lms[i].y * h] for i in FACE_6PTS], dtype=np.float64)

        focal = w
        cam   = np.array([[focal,0,w/2],[0,focal,h/2],[0,0,1]], dtype=np.float64)
        dist  = np.zeros((4,1))

        ok, rvec, _ = cv2.solvePnP(MODEL_POINTS, img_pts, cam, dist, flags=cv2.SOLVEPNP_ITERATIVE)
        if not ok:
            return 70.0

        rmat, _ = cv2.Rodrigues(rvec)
        pitch = math.degrees(math.atan2(-rmat[2][1], rmat[2][2]))
        yaw   = math.degrees(math.atan2(rmat[2][0], math.sqrt(rmat[2][1]**2 + rmat[2][2]**2)))

        yaw_pen   = max(0, abs(yaw)   - HEAD_YAW_THRESHOLD)   * 2.5
        pitch_pen = max(0, abs(pitch) - HEAD_PITCH_THRESHOLD) * 2.5
        return max(0.0, 100.0 - yaw_pen - pitch_pen)

    def _eye_ear_score(self, face_landmarks) -> float:
        """
        Eye Aspect Ratio (EAR).  Open eyes ≈ 0.28–0.35, closed ≈ 0.10.
        Returns 0–100.
        """
        lms = face_landmarks.landmark
        def ear(idxs):
            pts = [(lms[i].x, lms[i].y) for i in idxs]
            v1 = math.dist(pts[1], pts[5])
            v2 = math.dist(pts[2], pts[4])
            h  = math.dist(pts[0], pts[3])
            return (v1 + v2) / (2.0 * h + 1e-6)
        avg = (ear(LEFT_EYE) + ear(RIGHT_EYE)) / 2.0
        return round(min(100.0, max(0.0, (avg - 0.10) / 0.25 * 100.0)), 1)

    def _posture_score(self, pose_landmarks) -> float:
        """
        Checks shoulder level and ear-over-shoulder alignment.
        Slouching or leaning heavily reduces score.
        """
        lms = pose_landmarks.landmark
        PL  = self._mp_pos.PoseLandmark
        def lm(n): return lms[PL[n].value]
        ls, rs = lm('LEFT_SHOULDER'), lm('RIGHT_SHOULDER')
        le, re = lm('LEFT_EAR'),      lm('RIGHT_EAR')
        slope   = abs(ls.y - rs.y) * 200
        forward = abs(((le.x+re.x)/2) - ((ls.x+rs.x)/2)) * 150
        return round(max(0.0, 100.0 - slope - forward), 1)

    def _detect_objects(self, frame, session_id):
        """YOLOv8n inference — phones, laptops, etc."""
        if not self.yolo: return
        results = self.yolo(frame, verbose=False, conf=0.45)
        for r in results:
            for box in r.boxes:
                cls_id = int(box.cls[0])
                if cls_id in VIOLATION_OBJECTS:
                    vtype, severity = VIOLATION_OBJECTS[cls_id]
                    conf = float(box.conf[0])
                    key  = (None, vtype)
                    if self._check_cooldown(key, 300):
                        import os
                        evidence_dir = os.path.join("static", "evidence")
                        os.makedirs(evidence_dir, exist_ok=True)
                        filename = f"{vtype}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
                        filepath = os.path.join(evidence_dir, filename)
                        cv2.imwrite(filepath, frame)
                        web_path = f"/static/evidence/{filename}"
                        print(f"[Evidence] Saved: {filepath}")
                        student_id = getattr(
                            self,
                            "last_recognized_student_id",
                            None
                            )
                        print("Recognized:", self.last_recognized_student_id)
                        self._emit_violation(
                            session_id,
                            student_id,
                            vtype,
                            severity,
                            conf,
                            web_path
                            )
                        self.violations_this_hour += 1

    def _identify_faces(self, rgb_frame, session_id):
        """Match detected faces against enrolled student encodings."""
        if not FACE_RECOG_AVAILABLE: return
        small = cv2.resize(rgb_frame, (0,0), fx=0.5, fy=0.5)
        locs  = face_recognition.face_locations(small)
        encs  = face_recognition.face_encodings(small, locs)
        for enc in encs:
            matches   = face_recognition.compare_faces(self.known_encodings, enc, tolerance=0.65)
            distances = face_recognition.face_distance(self.known_encodings, enc)
            print("Distances:", distances)
            if len(distances) > 0:
                print("Best distance:", np.min(distances))
            if True in matches:
                best = np.argmin(distances)
                print("Matches:", matches)
                print("Best:", best)
                print("Distance:", distances[best])
                if matches[best]:
                    student_id   = self.known_ids[best]
                    student_name = self.known_names[best]
                    self.last_recognized_student_id = student_id
                    self.last_recognized_student_name = student_name
                    print(f"Recognized: {student_name}")
                    conf = round(1.0 - float(distances[best]), 3)
                    self.socketio.emit(
                        'face_identified',
                        {
                            'student_id': student_id,
                            'student_name': student_name,
                            'confidence': conf,
                            'timestamp': datetime.utcnow().isoformat(),
                        }
                        )
            else:
                # Unknown person
                key = (None, 'unknown_person')
                if self._check_cooldown(key, 600):
                    self._emit_violation(session_id, None, 'unknown_person', 'medium', 0.87)

    def _blur_face(self, frame, face_lms, w, h):
        xs = [lm.x * w for lm in face_lms.landmark]
        ys = [lm.y * h for lm in face_lms.landmark]
        x1, y1 = max(0, int(min(xs))-10), max(0, int(min(ys))-10)
        x2, y2 = min(w, int(max(xs))+10), min(h, int(max(ys))+10)
        roi = frame[y1:y2, x1:x2]
        if roi.size > 0:
            frame[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (55,55), 30)

    # ── Simulation mode ─────────────────────────────────────────────────────

    def _simulate(self, session_id: int):
        """
        Generates realistic synthetic data when no camera is available.
        Perfect for demos, development, and presentations.
        """
        import random
        print('[Monitor] SIMULATION MODE ACTIVE — no real camera required')
        base = 72.0

        while self._running:
            base = max(40, min(95, base + random.uniform(-3, 3)))
            att  = round(base, 1)
            self.current_attention = att
            self.student_count     = random.randint(25, 32)

            payload = {
                'session_id':    session_id,
                'attention':     att,
                'head_pose':     round(min(100, max(0, att + random.uniform(-8, 8))), 1),
                'eye_gaze':      round(min(100, max(0, att + random.uniform(-12, 5))), 1),
                'posture':       round(min(100, max(0, att + random.uniform(-5, 10))), 1),
                'student_count': self.student_count,
                'timestamp':     datetime.utcnow().isoformat(),
                'simulated':     True,
            }
            self.socketio.emit('attention_update', payload)
            self._post_attention_log(payload)

            if random.random() < 0.10:
                vtype    = random.choice(['phone_use','sleeping','side_talking','distraction'])
                severity = random.choice(['low','medium','high'])
                self._emit_violation(session_id, None, vtype, severity, round(random.uniform(0.6,0.95),2))
                self.violations_this_hour += 1

            if att < 55:
                self.socketio.emit('alert_triggered', {
                    'priority': 'medium', 'message': f'Group attention at {att}%',
                    'alert_type': 'attention_drop', 'timestamp': datetime.utcnow().isoformat(),
                })

            time.sleep(3)

    # ── Helpers ─────────────────────────────────────────────────────────────

    def _emit_violation(self, session_id, student_id, vtype, severity, confidence,evidence_image_path=None):
        payload = {
            'session_id': session_id, 'student_id': student_id,
            'type': vtype, 'severity': severity, 'confidence': confidence,'evidence_image_path': evidence_image_path,
            'timestamp': datetime.utcnow().isoformat(),
        }
        self.socketio.emit('violation_detected', payload)
        self._post_violation(payload)

    def _check_cooldown(self, key, cooldown_secs=300) -> bool:
        now = time.time()
        if key in self._cooldowns and now - self._cooldowns[key] < cooldown_secs:
            return False
        self._cooldowns[key] = now
        return True

    def _post_attention_log(self, p):
        try:
            import requests
            requests.post('http://127.0.0.1:5000/api/attention', json={
                'session_id': p['session_id'], 'score': p['attention'],
                'head_pose': p.get('head_pose',0), 'eye_gaze': p.get('eye_gaze',0),
                'posture':   p.get('posture',0),
            }, timeout=2)
        except Exception: pass

    def _post_violation(self, p):
        try:
            import requests
            requests.post(
                'http://127.0.0.1:5000/api/violations',
                json={
                    'session_id': p['session_id'],
                    'student_id': p.get('student_id'),
                    'type': p['type'],
                    'severity': p['severity'],
                    'confidence': p['confidence'],
                    'evidence_image_path': p.get('evidence_image_path'),
                    },
                    timeout=2
                    )
        except Exception: pass
