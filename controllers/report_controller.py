"""
controllers/report_controller.py
"""
import os
from flask import request, send_file

from services.report_generator import generate_docx, generate_pdf
from utils.responses import fail, ok
from utils.validators import clamp_int


def generate():
    fmt = (request.args.get("format") or "pdf").lower()
    days = clamp_int(request.args.get("days"), 7, 1, 90)
    try:
        if fmt == "docx":
            path = generate_docx(days)
            mt = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        elif fmt == "pdf":
            path = generate_pdf(days)
            mt = "application/pdf"
        else:
            return fail("format must be 'pdf' or 'docx'", 400)
    except Exception as e:
        return fail(f"Report generation failed: {str(e)}", 500)
    
    return send_file(path, mimetype=mt, as_attachment=True,
                     download_name=os.path.basename(path))


def list_reports():
    out_dir = "./reports_out"
    if not os.path.isdir(out_dir):
        return ok([])
    items = []
    for name in sorted(os.listdir(out_dir), reverse=True)[:50]:
        full = os.path.join(out_dir, name)
        st = os.stat(full)
        items.append({"filename": name, "size": st.st_size,
                      "modified": st.st_mtime})
    return ok(items)

