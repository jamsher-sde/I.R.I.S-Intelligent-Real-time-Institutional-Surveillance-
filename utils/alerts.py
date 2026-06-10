"""
ClassGuard AI — Alert Engine
Handles violation escalation, priority assignment, and WebSocket alert emission.
"""

from datetime import datetime, timedelta
from database.models import Alert, Violation


class AlertEngine:
    """
    Rule-based alert engine:
    - Low:    first offence in session
    - Medium: 2+ offences in 30 minutes
    - High:   3+ offences in 10 minutes (auto-escalate)
    """

    SEVERITY_THRESHOLDS = {
        'phone_use':     {'medium': 2, 'high': 3, 'window_m': 10},
        'sleeping':      {'medium': 1, 'high': 2, 'window_m': 15},
        'side_talking':  {'medium': 3, 'high': 5, 'window_m': 20},
        'distraction':   {'medium': 3, 'high': 5, 'window_m': 30},
        'unknown_person':{'medium': 1, 'high': 2, 'window_m': 60},
        'default':       {'medium': 2, 'high': 4, 'window_m': 20},
    }

    PRIORITY_MESSAGES = {
        'low':    'Minor behavioural event detected',
        'medium': 'Repeated violation — attention required',
        'high':   'ESCALATED: Persistent violation — immediate action recommended',
    }

    def check_and_alert(self, violation: Violation, socketio, db):
        """
        Evaluate the new violation against history and
        emit an alert if thresholds are exceeded.
        """
        thresholds = self.SEVERITY_THRESHOLDS.get(
            violation.violation_type,
            self.SEVERITY_THRESHOLDS['default']
        )
        window = timedelta(minutes=thresholds['window_m'])
        since = datetime.utcnow() - window

        # Count recent violations of same type for this student in this session
        q = Violation.query.filter(
            Violation.session_id == violation.session_id,
            Violation.violation_type == violation.violation_type,
            Violation.timestamp >= since,
        )
        if violation.student_id:
            q = q.filter(Violation.student_id == violation.student_id)

        count = q.count()

        # Determine priority
        if count >= thresholds['high']:
            priority = 'high'
        elif count >= thresholds['medium']:
            priority = 'medium'
        else:
            priority = 'low'

        student_name = violation.student.name if violation.student else 'Unknown student'
        message = (
            f"{student_name} — {violation.violation_type.replace('_', ' ').title()} "
            f"({count}× in {thresholds['window_m']} min). {self.PRIORITY_MESSAGES[priority]}"
        )

        # Only persist medium/high alerts (low are transient)
        if priority in ('medium', 'high'):
            alert = Alert(
                session_id=violation.session_id,
                student_id=violation.student_id,
                message=message,
                priority=priority,
                alert_type=f"{violation.violation_type}_repeat",
                timestamp=datetime.utcnow()
            )
            db.session.add(alert)
            db.session.commit()

        # Always emit via WebSocket for live dashboard
        socketio.emit('alert_triggered', {
            'priority': priority,
            'message': message,
            'student_id': violation.student_id,
            'student_name': student_name,
            'violation_type': violation.violation_type,
            'count': count,
            'timestamp': datetime.utcnow().isoformat(),
        })
