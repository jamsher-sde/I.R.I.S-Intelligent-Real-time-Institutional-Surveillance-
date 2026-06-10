"""
ClassGuard AI — Recommendation Engine
Rule-based + heuristic AI recommendations based on session patterns.
"""

from datetime import datetime, timedelta
from database.models import AttentionLog, Violation, Alert


class RecommendationEngine:
    """
    Analyses live session data and returns actionable recommendations
    for the faculty dashboard.
    """

    def generate(self, session_id, db) -> list:
        recs = []
        now = datetime.utcnow()
        last_15m = now - timedelta(minutes=15)
        last_30m = now - timedelta(minutes=30)

        # --- 1. Attention trend ---
        recent_logs = AttentionLog.query.filter(
            AttentionLog.session_id == session_id,
            AttentionLog.timestamp >= last_15m
        ).all()

        if recent_logs:
            avg_attn = sum(l.score for l in recent_logs) / len(recent_logs)
            older_logs = AttentionLog.query.filter(
                AttentionLog.session_id == session_id,
                AttentionLog.timestamp >= last_30m,
                AttentionLog.timestamp < last_15m
            ).all()
            old_avg = sum(l.score for l in older_logs) / len(older_logs) if older_logs else avg_attn

            if avg_attn < 55:
                recs.append({
                    'type': 'break',
                    'priority': 'high',
                    'icon': '☕',
                    'title': 'Take a short break',
                    'description': (
                        f'Average attention is {avg_attn:.0f}% — well below the 65% threshold. '
                        'A 5–7 minute break typically restores engagement by 15–20%.'
                    ),
                    'action': 'break_5min',
                })
            elif avg_attn < 65 and (old_avg - avg_attn) > 5:
                recs.append({
                    'type': 'activity',
                    'priority': 'medium',
                    'icon': '🙋',
                    'title': 'Engage with an interactive activity',
                    'description': (
                        f'Attention has dropped {old_avg - avg_attn:.0f}% in the last 15 min. '
                        'Try a quick Q&A, pair-programming task, or quiz to re-engage students.'
                    ),
                    'action': 'activity_qa',
                })

        # --- 2. Repeat offenders ---
        repeat_offenders = db.session.execute(
            db.text("""
                SELECT student_id, COUNT(*) as cnt
                FROM violations
                WHERE session_id = :sid AND timestamp >= :since
                  AND student_id IS NOT NULL
                GROUP BY student_id
                HAVING cnt >= 3
                ORDER BY cnt DESC
                LIMIT 3
            """),
            {'sid': session_id, 'since': last_30m.isoformat()}
        ).fetchall()

        for row in repeat_offenders:
            from database.models import Student
            student = Student.query.get(row[0])
            if student:
                recs.append({
                    'type': 'intervention',
                    'priority': 'high',
                    'icon': '👤',
                    'title': f'Address {student.name} privately',
                    'description': (
                        f'{student.name} has {row[1]} violations in the last 30 min. '
                        'A private conversation or seating change is recommended before the next session.'
                    ),
                    'action': f'intervene_student_{student.id}',
                })

        # --- 3. Group violations spike ---
        total_viols = Violation.query.filter(
            Violation.session_id == session_id,
            Violation.timestamp >= last_15m
        ).count()

        if total_viols > 10:
            recs.append({
                'type': 'pace',
                'priority': 'medium',
                'icon': '🐢',
                'title': 'Slow down the lecture pace',
                'description': (
                    f'{total_viols} violations in 15 min suggests cognitive overload. '
                    'Pause, recap the last topic, and check for understanding before continuing.'
                ),
                'action': 'slow_pace',
            })

        # --- 4. High alerts ---
        high_alerts = Alert.query.filter(
            Alert.session_id == session_id,
            Alert.priority == 'high',
            Alert.timestamp >= last_30m,
            Alert.is_read == False
        ).count()

        if high_alerts >= 2:
            recs.append({
                'type': 'authority',
                'priority': 'high',
                'icon': '🚨',
                'title': 'Consider escalating to administration',
                'description': (
                    f'{high_alerts} high-priority alerts in 30 min. '
                    'If behaviour persists, escalate to department head per institutional policy.'
                ),
                'action': 'escalate_admin',
            })

        # --- 5. Default positive recommendation ---
        if not recs:
            recs.append({
                'type': 'positive',
                'priority': 'low',
                'icon': '✅',
                'title': 'Class is on track',
                'description': (
                    'Attention and discipline levels are within acceptable range. '
                    'Consider a brief recap at the 45-minute mark to consolidate learning.'
                ),
                'action': None,
            })

        return recs
