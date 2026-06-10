"""
ClassGuard AI — PDF Report Generator
Generates professional session, student, and weekly reports using ReportLab.
"""

import os
import io
from datetime import datetime, timedelta
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether
)
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.graphics import renderPDF

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
BRAND_BLUE   = colors.HexColor('#185FA5')
BRAND_DARK   = colors.HexColor('#1a1a2e')
LIGHT_GRAY   = colors.HexColor('#F1EFE8')
MED_GRAY     = colors.HexColor('#D3D1C7')
RED_ACCENT   = colors.HexColor('#E24B4A')
GREEN_ACCENT = colors.HexColor('#639922')
AMBER_ACCENT = colors.HexColor('#EF9F27')

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), '..', 'static', 'reports')
os.makedirs(OUTPUT_DIR, exist_ok=True)


def _header_footer(canvas, doc):
    canvas.saveState()
    w, h = A4
    # Header bar
    canvas.setFillColor(BRAND_BLUE)
    canvas.rect(0, h - 1.5*cm, w, 1.5*cm, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont('Helvetica-Bold', 12)
    canvas.drawString(1.5*cm, h - 1.0*cm, 'ClassGuard AI — Discipline Report')
    canvas.setFont('Helvetica', 9)
    canvas.drawRightString(w - 1.5*cm, h - 1.0*cm, datetime.now().strftime('%d %b %Y %H:%M'))
    # Footer
    canvas.setFillColor(MED_GRAY)
    canvas.rect(0, 0, w, 0.8*cm, fill=1, stroke=0)
    canvas.setFillColor(BRAND_DARK)
    canvas.setFont('Helvetica', 8)
    canvas.drawString(1.5*cm, 0.25*cm, 'Confidential — For authorised faculty use only')
    canvas.drawRightString(w - 1.5*cm, 0.25*cm, f'Page {doc.page}')
    canvas.restoreState()


def _build_doc(filename):
    path = os.path.join(OUTPUT_DIR, filename)
    doc = SimpleDocTemplate(
        path,
        pagesize=A4,
        topMargin=2.2*cm,
        bottomMargin=1.5*cm,
        leftMargin=1.5*cm,
        rightMargin=1.5*cm,
    )
    return doc, path


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle('SectionHead', fontName='Helvetica-Bold', fontSize=13,
                          textColor=BRAND_BLUE, spaceAfter=6, spaceBefore=12))
    ss.add(ParagraphStyle('SubHead', fontName='Helvetica-Bold', fontSize=10,
                          textColor=BRAND_DARK, spaceAfter=4))
    ss.add(ParagraphStyle('Body', fontName='Helvetica', fontSize=9,
                          textColor=BRAND_DARK, spaceAfter=4, leading=14))
    ss.add(ParagraphStyle('Caption', fontName='Helvetica-Oblique', fontSize=8,
                          textColor=colors.gray, spaceAfter=2))
    ss.add(ParagraphStyle('CellC', fontName='Helvetica', fontSize=8,
                          alignment=TA_CENTER))
    return ss


def _score_bar(score, width=120, height=10) -> Drawing:
    """Draw a simple horizontal progress bar."""
    d = Drawing(width, height)
    # Background
    d.add(Rect(0, 0, width, height, fillColor=LIGHT_GRAY, strokeColor=None))
    # Fill
    fill_w = max(0, min(width, width * score / 100))
    c = GREEN_ACCENT if score >= 75 else (AMBER_ACCENT if score >= 50 else RED_ACCENT)
    d.add(Rect(0, 0, fill_w, height, fillColor=c, strokeColor=None))
    d.add(String(fill_w + 3, 2, f'{score:.0f}%', fontSize=7, fillColor=BRAND_DARK))
    return d


class ReportGenerator:

    # ------------------------------------------------------------------
    # Session report
    # ------------------------------------------------------------------

    def generate_session_pdf(self, sess, db) -> str:
        from database.models import AttentionLog, Violation, Alert, Student
        doc, path = _build_doc(f'session_{sess.id}_{datetime.now().strftime("%Y%m%d_%H%M")}.pdf')
        ss = _styles()
        story = []

        # --- Title block ---
        story.append(Spacer(1, 0.3*cm))
        title = f'Session Report — {sess.classroom.name if sess.classroom else "Class"}'
        story.append(Paragraph(title, ss['SectionHead']))
        story.append(HRFlowable(width='100%', color=BRAND_BLUE, thickness=1))
        story.append(Spacer(1, 0.3*cm))

        # --- Session meta ---
        meta = [
            ['Session ID', str(sess.id), 'Faculty', 'Prof. Praveen Kumar'],
            ['Start', sess.start_time.strftime('%d %b %Y %H:%M') if sess.start_time else '—',
             'End', sess.end_time.strftime('%H:%M') if sess.end_time else 'Ongoing'],
            ['Duration', f"{sess.duration_seconds // 60} min", 'Students', str(sess.student_count)],
        ]
        t = Table(meta, colWidths=[3*cm, 6*cm, 3*cm, 5*cm])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (0,-1), LIGHT_GRAY),
            ('BACKGROUND', (2,0), (2,-1), LIGHT_GRAY),
            ('FONTNAME', (0,0), (-1,-1), 'Helvetica'),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('GRID', (0,0), (-1,-1), 0.3, MED_GRAY),
            ('ROWBACKGROUNDS', (0,0), (-1,-1), [colors.white, colors.HexColor('#fafafa')]),
        ]))
        story.append(t)
        story.append(Spacer(1, 0.5*cm))

        # --- Summary stats ---
        story.append(Paragraph('Summary Statistics', ss['SectionHead']))
        logs = AttentionLog.query.filter_by(session_id=sess.id).all()
        viols = Violation.query.filter_by(session_id=sess.id).all()
        alerts = Alert.query.filter_by(session_id=sess.id).all()

        avg_attn = sum(l.score for l in logs) / len(logs) if logs else 0
        high_alerts = sum(1 for a in alerts if a.priority == 'high')
        viol_types = {}
        for v in viols:
            viol_types[v.violation_type] = viol_types.get(v.violation_type, 0) + 1

        stats = [
            ['Metric', 'Value', 'Status'],
            ['Average Attention Score', f'{avg_attn:.1f}%', 'Good' if avg_attn >= 70 else ('Fair' if avg_attn >= 55 else 'Poor')],
            ['Total Violations', str(len(viols)), 'Low' if len(viols) < 5 else 'High'],
            ['Total Alerts', str(len(alerts)), f'{high_alerts} High priority'],
            ['Attention Logs Recorded', str(len(logs)), '—'],
        ]
        t2 = Table(stats, colWidths=[7*cm, 5*cm, 5*cm])
        t2.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), BRAND_BLUE),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTNAME', (0,1), (-1,-1), 'Helvetica'),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('GRID', (0,0), (-1,-1), 0.3, MED_GRAY),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, LIGHT_GRAY]),
            ('ALIGN', (1,0), (-1,-1), 'CENTER'),
        ]))
        story.append(t2)
        story.append(Spacer(1, 0.5*cm))

        # --- Violation breakdown ---
        if viol_types:
            story.append(Paragraph('Violation Breakdown', ss['SectionHead']))
            vt_data = [['Violation Type', 'Count', 'Percentage']]
            total_v = len(viols)
            for vt, cnt in sorted(viol_types.items(), key=lambda x: -x[1]):
                pct = cnt / total_v * 100 if total_v else 0
                vt_data.append([vt.replace('_', ' ').title(), str(cnt), f'{pct:.1f}%'])
            t3 = Table(vt_data, colWidths=[9*cm, 4*cm, 4*cm])
            t3.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (-1,0), BRAND_BLUE),
                ('TEXTCOLOR', (0,0), (-1,0), colors.white),
                ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
                ('FONTNAME', (0,1), (-1,-1), 'Helvetica'),
                ('FONTSIZE', (0,0), (-1,-1), 9),
                ('GRID', (0,0), (-1,-1), 0.3, MED_GRAY),
                ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, LIGHT_GRAY]),
                ('ALIGN', (1,0), (-1,-1), 'CENTER'),
            ]))
            story.append(t3)
            story.append(Spacer(1, 0.5*cm))

        # --- Recommendations section ---
        story.append(Paragraph('AI Recommendations', ss['SectionHead']))
        if avg_attn < 60:
            story.append(Paragraph('⚠ Attention was critically low. Consider shorter lecture blocks and more interactive activities in the next session.', ss['Body']))
        if len(viols) > 15:
            story.append(Paragraph('⚠ High violation count. Review seating arrangements and consider stricter phone policy.', ss['Body']))
        if high_alerts > 2:
            story.append(Paragraph('🚨 Multiple high-priority alerts were triggered. Immediate follow-up with involved students is recommended.', ss['Body']))
        story.append(Paragraph('✅ Continue regular monitoring to track improvement trends.', ss['Body']))

        doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
        return path

    # ------------------------------------------------------------------
    # Student report
    # ------------------------------------------------------------------

    def generate_student_pdf(self, student, db) -> str:
        from database.models import AttentionLog, Violation
        doc, path = _build_doc(f'student_{student.id}_{datetime.now().strftime("%Y%m%d")}.pdf')
        ss = _styles()
        story = []

        story.append(Spacer(1, 0.3*cm))
        story.append(Paragraph(f'Student Discipline Report — {student.name}', ss['SectionHead']))
        story.append(HRFlowable(width='100%', color=BRAND_BLUE, thickness=1))
        story.append(Spacer(1, 0.3*cm))

        # Student info
        info = [
            ['Name', student.name, 'Roll No.', student.roll_number or '—'],
            ['Email', student.email or '—', 'Class', student.classroom.name if student.classroom else '—'],
        ]
        t = Table(info, colWidths=[3*cm, 7*cm, 3*cm, 4*cm])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (0,-1), LIGHT_GRAY),
            ('BACKGROUND', (2,0), (2,-1), LIGHT_GRAY),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('GRID', (0,0), (-1,-1), 0.3, MED_GRAY),
        ]))
        story.append(t)
        story.append(Spacer(1, 0.5*cm))

        # 30-day stats
        cutoff = datetime.utcnow() - timedelta(days=30)
        logs = AttentionLog.query.filter(
            AttentionLog.student_id == student.id,
            AttentionLog.timestamp >= cutoff
        ).all()
        viols = Violation.query.filter(
            Violation.student_id == student.id,
            Violation.timestamp >= cutoff
        ).all()

        avg_attn = sum(l.score for l in logs) / len(logs) if logs else 0
        disc_score = max(0, avg_attn - len(viols) * 5)

        story.append(Paragraph('30-Day Performance', ss['SectionHead']))
        perf = [
            ['Metric', 'Value'],
            ['Average Attention Score', f'{avg_attn:.1f}%'],
            ['Total Violations', str(len(viols))],
            ['Discipline Score', f'{disc_score:.1f}/100'],
        ]
        t2 = Table(perf, colWidths=[9*cm, 8*cm])
        t2.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), BRAND_BLUE),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('GRID', (0,0), (-1,-1), 0.3, MED_GRAY),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, LIGHT_GRAY]),
        ]))
        story.append(t2)

        doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
        return path

    # ------------------------------------------------------------------
    # Weekly summary report
    # ------------------------------------------------------------------

    def generate_weekly_pdf(self, db) -> str:
        from database.models import AttentionLog, Violation, Alert, Student, Session
        doc, path = _build_doc(f'weekly_{datetime.now().strftime("%Y_W%W")}.pdf')
        ss = _styles()
        story = []

        cutoff = datetime.utcnow() - timedelta(days=7)
        story.append(Spacer(1, 0.3*cm))
        story.append(Paragraph('Weekly Discipline Summary', ss['SectionHead']))
        story.append(HRFlowable(width='100%', color=BRAND_BLUE, thickness=1))
        story.append(Spacer(1, 0.3*cm))

        sessions = Session.query.filter(Session.start_time >= cutoff).all()
        viols = Violation.query.filter(Violation.timestamp >= cutoff).all()
        logs = AttentionLog.query.filter(AttentionLog.timestamp >= cutoff).all()

        avg_attn = sum(l.score for l in logs) / len(logs) if logs else 0

        story.append(Paragraph(f'Week of {cutoff.strftime("%d %b")} – {datetime.now().strftime("%d %b %Y")}', ss['Body']))
        story.append(Spacer(1, 0.3*cm))

        weekly = [
            ['Metric', 'This Week'],
            ['Sessions conducted', str(len(sessions))],
            ['Average attention', f'{avg_attn:.1f}%'],
            ['Total violations', str(len(viols))],
        ]
        t = Table(weekly, colWidths=[10*cm, 7*cm])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), BRAND_BLUE),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('GRID', (0,0), (-1,-1), 0.3, MED_GRAY),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, LIGHT_GRAY]),
        ]))
        story.append(t)
        doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
        return path
