"""
services/report_generator.py
Generate exception summary reports as PDF or DOCX.
"""
import os
from datetime import datetime, UTC, timedelta
from utils.logger import get_logger
from database.db_connection import query

log = get_logger("report_generator")

OUT_DIR = "./reports_out"
os.makedirs(OUT_DIR, exist_ok=True)


def _fetch_data(days: int) -> dict:
    deviations = query(
    """
    SELECT
        id,
        plant,
        line,
        metric,
        severity,
        status,
        actual_value,
        expected_value,
        deviation_pct,
        created_at,
        department,
        machine
    FROM deviations
    WHERE created_at >= NOW() - INTERVAL %s DAY
    ORDER BY created_at DESC
    LIMIT 500
    """,
    (days,),
)
    tickets = query(
        "SELECT ticket_ref, plant, department, machine, issue, priority, "
        "       status, assigned_to, raising_time "
        "FROM tickets WHERE created_at >= NOW() - INTERVAL %s DAY "
        "ORDER BY raising_time DESC LIMIT 200",
        (days,),
    )
    counts = query(
        "SELECT severity, COUNT(*) AS cnt FROM deviations "
        "WHERE created_at >= NOW() - INTERVAL %s DAY GROUP BY severity",
        (days,),
    )
    return {"deviations": deviations, "tickets": tickets, "counts": counts}


def generate_pdf(days: int = 7) -> str:
    """Generate a PDF report. Returns file path."""
    data = _fetch_data(days)
    ts   = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    path = os.path.join(OUT_DIR, f"apea_report_{ts}.pdf")

    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet

        doc    = SimpleDocTemplate(path, pagesize=A4)
        styles = getSampleStyleSheet()
        story  = []

        story.append(Paragraph(f"APEA Exception Report — Last {days} Days", styles["Title"]))
        story.append(Paragraph(f"Generated: {(datetime.now(UTC) + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d %H:%M IST')}", styles["Normal"]))
        story.append(Spacer(1, 20))

        # Summary counts
        story.append(Paragraph("Exception Summary by Severity", styles["Heading2"]))
        count_data = [["Severity", "Count"]] + [[r["severity"], str(r["cnt"])] for r in data["counts"]]
        t = Table(count_data, colWidths=[200, 100])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.grey),
            ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
            ("GRID",       (0, 0), (-1, -1), 0.5, colors.black),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.lightgrey]),
        ]))
        story.append(t)
        story.append(Spacer(1, 20))

        # Exceptions table
        story.append(Paragraph("Recent Exceptions", styles["Heading2"]))
        if data["deviations"]:
            cols = ["Plant", "Dept", "Metric", "Severity", "Actual", "Expected", "Time"]
            rows = [[str(r.get("plant",""))[:20], str(r.get("department",""))[:15],
                     str(r.get("metric",""))[:20], str(r.get("severity","")),
                     str(r.get("actual_value","")), str(r.get("expected_value","")),
                     str(r.get("created_at",""))[:16]] for r in data["deviations"][:50]]
            tbl = Table([cols] + rows, repeatRows=1)
            tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.darkblue),
                ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
                ("FONTSIZE",   (0, 0), (-1, -1), 8),
                ("GRID",       (0, 0), (-1, -1), 0.25, colors.grey),
            ]))
            story.append(tbl)
        else:
            story.append(Paragraph("No exceptions in this period.", styles["Normal"]))

        doc.build(story)
        log.info("PDF report generated: %s", path)
        return path

    except ImportError as e:
        log.error("reportlab not installed, cannot generate PDF: %s", e)
        # Instead of fake PDF, raise error so controller can handle it
        raise RuntimeError("PDF generation library 'reportlab' is missing")
    except Exception as e:
        log.error("Failed to generate PDF report: %s", e)
        if os.path.exists(path):
            os.remove(path)
        raise


def generate_docx(days: int = 7) -> str:
    """Generate a DOCX report. Returns file path."""
    data = _fetch_data(days)
    ts   = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    path = os.path.join(OUT_DIR, f"apea_report_{ts}.docx")

    try:
        from docx import Document
        from docx.shared import Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        doc = Document()
        doc.add_heading(f"APEA Exception Report — Last {days} Days", 0)
        doc.add_paragraph(f"Generated: {(datetime.now(UTC) + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d %H:%M IST')}")
        doc.add_heading("Exception Summary by Severity", level=1)

        t = doc.add_table(rows=1, cols=2)
        t.style = "Table Grid"
        hdr = t.rows[0].cells
        hdr[0].text = "Severity"
        hdr[1].text = "Count"
        for r in data["counts"]:
            row = t.add_row().cells
            row[0].text = str(r.get("severity", ""))
            row[1].text = str(r.get("cnt", ""))

        doc.add_heading("Recent Exceptions (top 50)", level=1)
        t2 = doc.add_table(rows=1, cols=6)
        t2.style = "Table Grid"
        hdrs = t2.rows[0].cells
        for i, h in enumerate(["Plant", "Machine", "Metric", "Severity", "Actual", "Time"]):
            hdrs[i].text = h
        for r in data["deviations"][:50]:
            row = t2.add_row().cells
            row[0].text = str(r.get("plant", ""))[:25]
            row[1].text = str(r.get("machine", ""))[:25]
            row[2].text = str(r.get("metric", ""))[:25]
            row[3].text = str(r.get("severity", ""))
            row[4].text = str(r.get("actual_value", ""))
            row[5].text = str(r.get("created_at", ""))[:16]

        doc.add_heading("Recent Tickets (top 50)", level=1)
        t3 = doc.add_table(rows=1, cols=5)
        t3.style = "Table Grid"
        hdrs3 = t3.rows[0].cells
        for i, h in enumerate(["Ticket Ref", "Plant", "Issue", "Priority", "Status"]):
            hdrs3[i].text = h
        for r in data["tickets"][:50]:
            row = t3.add_row().cells
            row[0].text = str(r.get("ticket_ref", ""))
            row[1].text = str(r.get("plant", ""))[:20]
            row[2].text = str(r.get("issue", ""))[:60]
            row[3].text = str(r.get("priority", ""))
            row[4].text = str(r.get("status", ""))

        doc.save(path)
        log.info("DOCX report generated: %s", path)
        return path

    except ImportError as e:
        log.error("python-docx not installed, cannot generate DOCX: %s", e)
        raise RuntimeError("DOCX generation library 'python-docx' is missing")
    except Exception as e:
        log.error("Failed to generate DOCX report: %s", e)
        if os.path.exists(path):
            os.remove(path)
        raise
