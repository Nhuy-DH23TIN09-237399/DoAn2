"""Hàm dùng chung giữa các blueprint: phân trang, CSV, bảng điểm, tổng quan giảng viên."""
import csv
import io

from flask import Response, make_response, render_template, request

from ai import predictor
from core.academics import (GRADE_STATUS, SECTION_SQL, apply_grade, current_semester, parse_score,
                            section_roster)
from core import attendance as att_mod
from core.db import audit, commit, execute, query

PER_PAGE = 15


def get_page():
    try:
        return max(1, int(request.args.get("page", 1)))
    except ValueError:
        return 1


def paginate(sql, params, page, per_page=PER_PAGE):
    total = query(f"SELECT COUNT(*) AS n FROM ({sql})", params, one=True)["n"]
    pages = max(1, -(-total // per_page))
    page = min(page, pages)
    rows = query(f"{sql} LIMIT ? OFFSET ?", (*params, per_page, (page - 1) * per_page))
    return rows, {"page": page, "pages": pages, "total": total}


def csv_response(filename, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response("﻿" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


def read_csv_upload(field="file"):
    f = request.files.get(field)
    if not f or not f.filename:
        return None, "Chưa chọn tệp CSV."
    if not f.filename.lower().endswith(".csv"):
        return None, "Chỉ nhận tệp .csv (lưu từ Excel bằng 'CSV UTF-8')."
    try:
        text = f.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "Tệp không phải mã UTF-8. Trong Excel chọn Lưu thành 'CSV UTF-8'."
    sample = text[:2000]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    return list(csv.reader(io.StringIO(text), delimiter=delim)), None


def credentials_page(title, creds, note=""):
    resp = make_response(render_template("shared/credentials.html", title=title, creds=creds, note=note))
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ----------------------------------------------------------------------------
# BẢNG ĐIỂM LỚP HỌC PHẦN (giảng viên + phòng đào tạo)
# ----------------------------------------------------------------------------
def gradesheet_save(section, form):
    roster = section_roster(section["id"])
    absence = att_mod.section_summary(section)[0]
    errors, updates, values = [], [], {}
    for e in roster:
        tag = e["student_code"]
        att = parse_score(form.get(f"att_{e['id']}"), f"{tag} – chuyên cần", errors)
        mid = parse_score(form.get(f"mid_{e['id']}"), f"{tag} – giữa kỳ", errors)
        fin = parse_score(form.get(f"fin_{e['id']}"), f"{tag} – cuối kỳ", errors)
        ab = absence.get(e["id"])
        if fin and ab and ab["banned"]:
            errors.append(f"{tag}: không đủ điều kiện dự thi (vắng {ab['missed']}/{ab['planned']} buổi), "
                          "điểm cuối kỳ phải là 0.")
        values[e["id"]] = {k: form.get(f"{k}_{e['id']}", "") for k in ("att", "mid", "fin")}
        if (att, mid, fin) != (e["attendance"], e["midterm"], e["final"]):
            updates.append((e["id"], att, mid, fin))
    if errors:
        return False, errors, values
    for eid, att, mid, fin in updates:
        total, letter, gpa4 = apply_grade(att, mid, fin)
        execute("UPDATE enrollments SET attendance=?, midterm=?, final=?, total=?, letter=?, gpa4=?, "
                "updated_at=datetime('now','localtime') WHERE id=?", (att, mid, fin, total, letter, gpa4, eid))
    if updates:
        audit("Cập nhật điểm", f"{section['code']}: {len(updates)} sinh viên")
    commit()
    return True, len(updates), values


def gradesheet_import(section):
    rows, err = read_csv_upload()
    if err:
        return False, [err]
    if not rows:
        return False, ["Tệp rỗng."]
    head = [h.strip().lower() for h in rows[0]]

    def col(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return None
    c_code = col("mã sv", "ma sv", "mã sinh viên", "student_code")
    c_att = col("chuyên cần", "chuyen can", "cc")
    c_mid = col("giữa kỳ", "giua ky", "gk")
    c_fin = col("cuối kỳ", "cuoi ky", "ck")
    if c_code is None:
        return False, ["Không thấy cột 'Mã SV' ở dòng tiêu đề."]
    roster = {e["student_code"].upper(): e for e in section_roster(section["id"])}
    errors, unknown, n = [], [], 0
    pending = []
    for i, r in enumerate(rows[1:], start=2):
        if not r or not r[c_code].strip():
            continue
        code = r[c_code].strip().upper()
        e = roster.get(code)
        if not e:
            unknown.append(code)
            continue

        def val(c, label, cur):
            if c is None or c >= len(r):
                return cur
            v = parse_score(r[c], f"Dòng {i} ({code}) – {label}", errors)
            return v if r[c].strip() else cur
        pending.append((e, val(c_att, "chuyên cần", e["attendance"]),
                        val(c_mid, "giữa kỳ", e["midterm"]), val(c_fin, "cuối kỳ", e["final"])))
    if errors:
        return False, errors[:15]
    for e, att, mid, fin in pending:
        total, letter, gpa4 = apply_grade(att, mid, fin)
        execute("UPDATE enrollments SET attendance=?, midterm=?, final=?, total=?, letter=?, gpa4=?, "
                "updated_at=datetime('now','localtime') WHERE id=?", (att, mid, fin, total, letter, gpa4, e["id"]))
        n += 1
    audit("Nhập điểm từ CSV", f"{section['code']}: {n} sinh viên")
    commit()
    msgs = [f"Đã cập nhật điểm cho {n} sinh viên."]
    if unknown:
        msgs.append(f"Bỏ qua {len(unknown)} mã không thuộc lớp: {', '.join(unknown[:8])}.")
    return True, msgs


def gradesheet_export(section):
    rows = section_roster(section["id"])
    return csv_response(f"bang_diem_{section['code']}.csv",
                        ["Mã SV", "Họ tên", "Lớp", "Chuyên cần", "Giữa kỳ", "Cuối kỳ", "Tổng kết", "Điểm chữ"],
                        [(r["student_code"], r["full_name"], r["class_code"],
                          *("" if r[k] is None else r[k] for k in ("attendance", "midterm", "final", "total",
                                                                   "letter"))) for r in rows])


# ----------------------------------------------------------------------------
# TỔNG QUAN GIẢNG VIÊN (dùng cho trang chủ GV và trợ lý AI)
# ----------------------------------------------------------------------------
RISK_HIGH = ("high", "critical", "impossible")


def teacher_overview(teacher_id):
    cur = current_semester()
    sections = [dict(s) for s in query(SECTION_SQL + " WHERE se.teacher_id = ? AND se.semester_id = ? "
                                       "ORDER BY c.name, se.code", (teacher_id, cur["id"]))]
    risky, engine = predictor.pending_predictions(" AND se.teacher_id = ?", (teacher_id,))
    by_sec = {}
    for r in risky:
        by_sec.setdefault(r["section_id"], []).append(r)
    for s in sections:
        preds = by_sec.get(s["id"], [])
        s["pass_rate"] = round(100 * sum(p["pred"]["pass_prob"] for p in preds) / len(preds)) if preds else None
        avg = query("SELECT ROUND(AVG(midterm), 2) a FROM enrollments WHERE section_id = ?", (s["id"],), one=True)
        s["avg_mid"] = avg["a"]
        s["n_risk"] = sum(1 for p in preds if p["pred"]["risk"] in RISK_HIGH)
        s["status_label"] = GRADE_STATUS[s["grade_status"]]
    advised = None
    cl = query("SELECT * FROM classes WHERE advisor_id = ? ORDER BY cohort DESC LIMIT 1", (teacher_id,), one=True)
    if cl:
        rows, _ = predictor.pending_predictions(" AND cl.id = ?", (cl["id"],))
        gpa = query("SELECT ROUND(SUM(e.gpa4 * c.credits) * 1.0 / SUM(c.credits), 2) g FROM enrollments e "
                    "JOIN sections se ON se.id = e.section_id JOIN courses c ON c.id = se.course_id "
                    "JOIN students s ON s.id = e.student_id WHERE s.class_id = ? AND e.total IS NOT NULL",
                    (cl["id"],), one=True)["g"]
        advised = {"class_id": cl["id"], "lop": cl["code"],
                   "si_so": query("SELECT COUNT(*) n FROM students WHERE class_id = ?", (cl["id"],), one=True)["n"],
                   "gpa_tb": gpa,
                   "so_sv_co_mon_nguy_co": len({r["student_id"] for r in rows if r["pred"]["risk"] in RISK_HIGH}),
                   "canh_bao_mo": query("SELECT COUNT(*) n FROM alerts a JOIN students s ON s.id = a.student_id "
                                        "WHERE s.class_id = ? AND a.status != 'resolved'", (cl["id"],), one=True)["n"]}
    return sections, risky, advised, engine
