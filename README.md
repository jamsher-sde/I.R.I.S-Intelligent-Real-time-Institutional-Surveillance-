# ClassGuard AI — Classroom Discipline Monitoring System
### Production-ready · Iris Edition · v2.4

---

## 🚀 Quick Start (5 minutes)

```bash
# 1. Clone / navigate to the project
cd classguard

# 2. Create and activate a virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the app
python app.py

# 5. Open browser
http://localhost:5000

# Default login:
#   Faculty: faculty@classguard.ai / faculty123
#   Admin:   admin@classguard.ai  / admin123
```

> **No camera?** The system automatically falls back to **simulation mode** — realistic
> AI-generated data so you can see every feature working without a webcam.

---

## 📁 Project Structure

```
classguard/
├── app.py                   # Main Flask app + REST API + SocketIO
├── requirements.txt
├── .env.example
│
├── monitor/
│   └── monitor.py           # AI engine: MediaPipe + YOLOv8 + face_recognition
│
├── database/
│   ├── models.py            # SQLAlchemy ORM models
│   └── db.sqlite3           # Auto-created on first run
│
├── utils/
│   ├── alerts.py            # Rule-based alert escalation engine
│   ├── recommendations.py   # AI recommendation engine
│   └── report_generator.py  # ReportLab PDF generator
│
├── templates/
│   ├── login.html           # Animated login page
│   ├── dashboard.html       # Full SaaS dashboard
│   └── reports.html         # Report generator page
│
└── static/
    ├── css/dashboard.css    # Dark/light theme design system
    ├── js/dashboard.js      # All frontend logic + SocketIO
    ├── assets/              # Uploaded face images
    └── reports/             # Generated PDF outputs
```

---

## 🧠 Architecture

```
Browser (Dashboard)
    │  WebSocket (SocketIO)
    │  REST API (JSON)
    ▼
Flask App (app.py)
    ├── REST Endpoints  → SQLite/PostgreSQL via SQLAlchemy
    ├── SocketIO Server → Real-time event broadcast
    └── Background Thread
            └── MonitorEngine (monitor.py)
                    ├── OpenCV — webcam capture
                    ├── MediaPipe FaceMesh — head pose + eye EAR
                    ├── MediaPipe Pose — body posture
                    ├── YOLOv8n — phone/object detection
                    └── face_recognition — student identification
                            └── POST /api/attention, /api/violations
                            └── socketio.emit('attention_update', ...)
```

---

## 🔗 REST API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/sessions/start` | Start monitoring session |
| POST | `/api/sessions/stop`  | Stop active session |
| GET  | `/api/dashboard/stats` | Live session stats |
| GET  | `/api/dashboard/attention_trend` | Chart data |
| GET  | `/api/dashboard/violations_trend` | Chart data |
| GET  | `/api/dashboard/heatmap` | Distraction heatmap |
| GET  | `/api/students` | All students |
| GET  | `/api/students/leaderboard` | Discipline leaderboard |
| GET  | `/api/violations` | Violation log |
| GET  | `/api/alerts` | Alert list |
| POST | `/api/alerts/read_all` | Mark all read |
| GET  | `/api/recommendations` | AI recommendations |
| GET  | `/api/classes` | Class list |
| GET  | `/api/reports/session/<id>/pdf` | Download session PDF |
| GET  | `/api/reports/student/<id>/pdf` | Download student PDF |
| GET  | `/api/reports/weekly/pdf` | Download weekly PDF |

---

## ⚙️ AI Components

### Attention Score (0–100%)
Weighted composite of three signals:
- **Head pose (40%)** — solvePnP from 6 MediaPipe FaceMesh landmarks → pitch + yaw angles
- **Eye gaze (30%)** — Eye Aspect Ratio (EAR) from 16 eye landmarks → open/closed proxy
- **Body posture (30%)** — MediaPipe Pose shoulder slope + head-forward lean

### Object Detection
YOLOv8n detects: phones (COCO class 67), laptops (73), books (76) — fires violations with 5-minute cooldown

### Face Recognition
dlib-based 128-dim face encoding → cosine distance match against stored student encodings

---

## 🗄️ Database Schema

| Table | Key columns |
|-------|-------------|
| `users` | id, name, email, role, password_hash |
| `classrooms` | id, name, room_number, schedule, faculty_id |
| `students` | id, name, roll_number, class_id, face_encoding |
| `sessions` | id, class_id, faculty_id, start_time, end_time, is_active |
| `violations` | id, student_id, session_id, type, severity, confidence |
| `attention_logs` | id, student_id, session_id, score, head_pose, eye_gaze, posture |
| `alerts` | id, session_id, student_id, message, priority, is_read |

---

## 🚢 Deployment (Production)

```bash
# Using gunicorn + eventlet
pip install gunicorn
gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:8000 app:app

# Or with Docker
docker build -t classguard .
docker run -p 8000:8000 classguard

# Environment variables for production:
SECRET_KEY=your-very-long-random-secret
DATABASE_URL=postgresql://user:pass@host/classguard
FLASK_ENV=production
```

---

## 🔒 Privacy & Compliance

- Face encodings stored as JSON blobs — **never sent to cloud**
- Face blurring toggle (GDPR mode) — Gaussian blur over detected faces
- Auto-anonymisation after 30 days (configurable)
- All AI inference runs **on-device** — no external API calls

---

## 🏗️ Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.11, Flask 3, Flask-SocketIO 5 |
| Database | SQLite (dev), PostgreSQL (prod) via SQLAlchemy |
| AI Vision | OpenCV 4.10, MediaPipe 0.10, YOLOv8n, face_recognition |
| Frontend | Vanilla JS, Chart.js 4.4, Socket.IO client |
| PDF | ReportLab 4.2 |
| Design | DM Sans + DM Mono, dark/light theme, CSS variables |

---

*Built for Cognizant technical review — ClassGuard AI Iris Edition v2.4*
