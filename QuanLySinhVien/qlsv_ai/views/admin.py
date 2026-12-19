"""Phòng đào tạo (quản trị): toàn quyền dữ liệu đào tạo, mô hình AI, tài khoản, giao diện."""
import json
import re
import sqlite3
from datetime import date, datetime, timedelta

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   url_for)
from werkzeug.security import generate_password_hash

from ai import assistant, predictor
from core import grading
from core.academics import (GENDERS, SECTION_SQL, STUDENT_STATUSES, WEEKDAYS, all_semesters,
                            apply_grade, build_timetable, current_semester, find_conflicts, get_section,
                            parse_score, schedule_rows, section_roster, student_insight, today_weekday)
from core import attendance as att_mod
from core import exams as exam_mod
from core import registration as reg_mod
from core import standing as standing_mod
from core.db import audit, commit, execute, get_db, get_setting, query, scalar, set_setting
from core.security import gen_password, is_safe_next, role_guard
from core import support as support_mod
from core import timetable as tt_mod
from core.themes import THEMES, resolve_theme, year_calendar

from .shared import (RISK_HIGH, credentials_page, csv_response, get_page, gradesheet_export,
                     gradesheet_import, gradesheet_save, paginate, read_csv_upload)

bp = Blueprint("admin", __name__, url_prefix="/admin")
bp.before_request(role_guard("admin"))

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^(0|\+84)\d{8,10}$")
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,30}$")
SEMESTER_RE = re.compile(r"^HK([1-3]) (\d{4})-(\d{4})$")


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _classes():
    return query("SELECT * FROM classes ORDER BY cohort DESC, code")


def _teachers():
    return query("SELECT * FROM teachers ORDER BY full_name")


# ----------------------------------------------------------------------------
# TỔNG QUAN
# ----------------------------------------------------------------------------
@bp.route("/")
def dashboard():
    cur = current_semester()
    rows, engine = predictor.pending_predictions()
    counts = predictor.risk_summary(rows)
    risky_students = {r["student_id"] for r in rows if r["pred"]["risk"] in RISK_HIGH}
    stats = {
        "students": scalar("SELECT COUNT(*) FROM students WHERE status = 'Đang học'"),
        "teachers": scalar("SELECT COUNT(*) FROM teachers"),
        "sections": scalar("SELECT COUNT(*) FROM sections WHERE semester_id = ?", (cur["id"],)),
        "alerts_new": scalar("SELECT COUNT(*) FROM alerts WHERE status = 'new'"),
        "alerts_open": scalar("SELECT COUNT(*) FROM alerts WHERE status != 'resolved'"),
        "risky_students": len(risky_students),
        "mid_entered": scalar("SELECT ROUND(100.0 * SUM(e.midterm IS NOT NULL) / COUNT(*)) FROM enrollments e "
                              "JOIN sections se ON se.id = e.section_id WHERE se.semester_id = ?", (cur["id"],)),
        "pass_rate": scalar("SELECT ROUND(100.0 * SUM(total >= ?) / COUNT(*), 1) FROM enrollments "
                            "WHERE total IS NOT NULL", (grading.PASS_SCORE,)),
    }
    letters = {r["letter"]: r["n"] for r in query("SELECT letter, COUNT(*) n FROM enrollments "
                                                  "WHERE letter IS NOT NULL GROUP BY letter")}
    dist = [(l, letters.get(l, 0)) for l in grading.LETTERS]
    stumbling = query(
        "SELECT c.code, c.name, COUNT(*) n, ROUND(AVG(e.total), 2) avg, "
        "ROUND(100.0 * SUM(e.total < ?) / COUNT(*), 1) fail_rate FROM enrollments e "
        "JOIN sections se ON se.id = e.section_id JOIN courses c ON c.id = se.course_id "
        "WHERE e.total IS NOT NULL GROUP BY c.id HAVING n >= 10 ORDER BY fail_rate DESC, avg LIMIT 6",
        (grading.PASS_SCORE,))
    trend = query(
        "SELECT sm.code, ROUND(SUM(e.gpa4 * c.credits) * 1.0 / SUM(c.credits), 2) gpa FROM enrollments e "
        "JOIN sections se ON se.id = e.section_id JOIN courses c ON c.id = se.course_id "
        "JOIN semesters sm ON sm.id = se.semester_id WHERE e.total IS NOT NULL "
        "GROUP BY sm.id ORDER BY sm.start_date")
    by_class = []
    for cl in _classes():
        n = scalar("SELECT COUNT(*) FROM students WHERE class_id = ?", (cl["id"],))
        k = len({r["student_id"] for r in rows if r["class_id"] == cl["id"] and r["pred"]["risk"] in RISK_HIGH})
        by_class.append({"code": cl["code"], "id": cl["id"], "n": n, "risky": k})
    return render_template("admin/dashboard.html", cur=cur, stats=stats, counts=counts, dist=dist,
                           stumbling=stumbling, gpa_trend=trend, by_class=by_class, engine=engine,
                           top=[r for r in rows if r["pred"]["risk"] in RISK_HIGH][:8],
                           run=predictor.active_run(), RISK=predictor.RISK)


# ----------------------------------------------------------------------------
# SINH VIÊN
# ----------------------------------------------------------------------------
STUDENT_FIELDS = ("student_code", "full_name", "dob", "gender", "email", "phone", "address", "class_id", "status")


def _parse_student(form, student_id=None):
    d = {k: form.get(k, "").strip() for k in STUDENT_FIELDS}
    d["student_code"] = d["student_code"].upper()
    errors = []
    if not re.fullmatch(r"[A-Z0-9]{4,15}", d["student_code"]):
        errors.append("Mã sinh viên gồm 4–15 chữ hoặc số, không dấu.")
    if not d["full_name"]:
        errors.append("Họ tên không được để trống.")
    try:
        if datetime.strptime(d["dob"], "%Y-%m-%d").date() >= date.today():
            errors.append("Ngày sinh phải trước hôm nay.")
    except ValueError:
        errors.append("Ngày sinh không hợp lệ.")
    if d["gender"] not in GENDERS:
        errors.append("Giới tính không hợp lệ.")
    if d["email"] and not EMAIL_RE.match(d["email"]):
        errors.append("Email không hợp lệ.")
    if d["phone"] and not PHONE_RE.match(d["phone"]):
        errors.append("Số điện thoại không hợp lệ (ví dụ 0912345678).")
    d["class_id"] = _int(d["class_id"])
    if not d["class_id"] or not query("SELECT 1 FROM classes WHERE id = ?", (d["class_id"],), one=True):
        errors.append("Hãy chọn lớp sinh hoạt.")
    if d["status"] not in STUDENT_STATUSES:
        d["status"] = "Đang học"
    if not errors and query("SELECT 1 FROM students WHERE student_code = ? AND id IS NOT ?",
                            (d["student_code"], student_id), one=True):
        errors.append("Mã sinh viên đã tồn tại.")
    return d, errors


@bp.route("/students")
def students():
    q = request.args.get("q", "").strip()
    cls = _int(request.args.get("class_id"))
    status = request.args.get("status", "")
    sql = ("SELECT s.*, c.code AS class_code, u.username, u.active AS account_active FROM students s "
           "JOIN classes c ON c.id = s.class_id LEFT JOIN users u ON u.id = s.user_id")
    where, params = [], []
    if q:
        where.append("(s.full_name LIKE ? OR s.student_code LIKE ? OR s.email LIKE ?)")
        params += [f"%{q}%"] * 3
    if cls:
        where.append("s.class_id = ?")
        params.append(cls)
    if status in STUDENT_STATUSES:
        where.append("s.status = ?")
        params.append(status)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY c.code, s.full_name COLLATE NOCASE"
    rows, pg = paginate(sql, tuple(params), get_page())
    return render_template("admin/students.html", rows=rows, pg=pg, q=q, cls=cls, status=status,
                           classes=_classes(), statuses=STUDENT_STATUSES,
                           args={"q": q, "class_id": cls or "", "status": status})


@bp.route("/students/export.csv")
def students_export():
    rows = query("SELECT s.student_code, s.full_name, s.dob, s.gender, s.email, s.phone, s.address, "
                 "c.code, s.status FROM students s JOIN classes c ON c.id = s.class_id ORDER BY c.code, s.full_name")
    return csv_response("sinh_vien.csv", ["Mã SV", "Họ tên", "Ngày sinh", "Giới tính", "Email", "SĐT",
                                          "Địa chỉ", "Mã lớp", "Tình trạng"], [tuple(r) for r in rows])


@bp.route("/students/import", methods=["POST"])
def students_import():
    rows, err = read_csv_upload()
    if err:
        flash(err, "error")
        return redirect(url_for("admin.students"))
    classes = {c["code"].upper(): c["id"] for c in _classes()}
    added, skipped, errors = 0, [], []
    for i, r in enumerate(rows[1:], start=2):
        if len(r) < 8 or not r[0].strip():
            continue
        dob = r[2].strip()
        for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
            try:
                dob = datetime.strptime(dob, fmt).strftime("%Y-%m-%d")
                break
            except ValueError:
                continue
        form = {"student_code": r[0], "full_name": r[1], "dob": dob, "gender": r[3].strip().capitalize(),
                "email": r[4], "phone": r[5], "address": r[6], "class_id": str(classes.get(r[7].strip().upper(), "")),
                "status": "Đang học"}
        d, errs = _parse_student(form)
        if errs:
            if "Mã sinh viên đã tồn tại." in errs:
                skipped.append(d["student_code"])
            else:
                errors.append(f"Dòng {i}: {errs[0]}")
            continue
        execute("INSERT INTO students (student_code, full_name, dob, gender, email, phone, address, class_id, status) "
                "VALUES (?,?,?,?,?,?,?,?,?)", tuple(d[k] for k in STUDENT_FIELDS))
        added += 1
    audit("Nhập sinh viên từ CSV", f"{added} mới")
    commit()
    flash(f"Đã thêm {added} sinh viên." + (f" Bỏ qua {len(skipped)} mã đã có." if skipped else ""), "success")
    for e in errors[:10]:
        flash(e, "error")
    return redirect(url_for("admin.students"))


@bp.route("/students/new", methods=["GET", "POST"])
def student_new():
    data = {k: "" for k in STUDENT_FIELDS}
    data.update(gender="Nam", status="Đang học")
    if request.method == "POST":
        data, errors = _parse_student(request.form)
        if not errors:
            sid = execute("INSERT INTO students (student_code, full_name, dob, gender, email, phone, address, "
                          "class_id, status) VALUES (?,?,?,?,?,?,?,?,?)", tuple(data[k] for k in STUDENT_FIELDS))
            audit("Thêm sinh viên", data["student_code"])
            commit()
            flash("Đã thêm sinh viên. Bạn có thể tạo tài khoản đăng nhập ngay ở trang hồ sơ.", "success")
            return redirect(url_for("admin.student_detail", student_id=sid))
        for e in errors:
            flash(e, "error")
    return render_template("admin/student_form.html", s=data, editing=False, classes=_classes(),
                           genders=GENDERS, statuses=STUDENT_STATUSES)


@bp.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
def student_edit(student_id):
    row = query("SELECT * FROM students WHERE id = ?", (student_id,), one=True)
    if not row:
        abort(404)
    data = dict(row)
    if request.method == "POST":
        data, errors = _parse_student(request.form, student_id)
        if not errors:
            execute("UPDATE students SET student_code=?, full_name=?, dob=?, gender=?, email=?, phone=?, address=?, "
                    "class_id=?, status=? WHERE id=?", (*(data[k] for k in STUDENT_FIELDS), student_id))
            if row["user_id"]:
                execute("UPDATE users SET full_name = ? WHERE id = ?", (data["full_name"], row["user_id"]))
            audit("Sửa sinh viên", data["student_code"])
            commit()
            flash("Đã lưu thông tin sinh viên.", "success")
            return redirect(url_for("admin.student_detail", student_id=student_id))
        for e in errors:
            flash(e, "error")
    return render_template("admin/student_form.html", s=data, editing=True, sid=student_id, classes=_classes(),
                           genders=GENDERS, statuses=STUDENT_STATUSES)


@bp.route("/students/<int:student_id>", methods=["GET", "POST"])
def student_detail(student_id):
    ins = student_insight(student_id)
    if ins is None:
        abort(404)
    ai = None
    if request.method == "POST" and request.form.get("action") == "advise":
        from core.academics import student_schedule
        ai = assistant.advise_for_advisor(ins, student_schedule(student_id, current_semester()["id"]))
        commit()
    notes = query("SELECT n.*, u.full_name AS author FROM advising_notes n LEFT JOIN users u ON u.id = n.author_id "
                  "WHERE n.student_id = ? ORDER BY n.created_at DESC", (student_id,))
    alerts = query("SELECT a.*, c.name AS course_name, u.full_name AS creator FROM alerts a "
                   "LEFT JOIN sections se ON se.id = a.section_id LEFT JOIN courses c ON c.id = se.course_id "
                   "LEFT JOIN users u ON u.id = a.created_by WHERE a.student_id = ? "
                   "ORDER BY a.status = 'resolved', a.created_at DESC", (student_id,))
    return render_template("shared/student_detail.html", ins=ins, s=ins["student"], notes=notes, alerts=alerts,
                           ai=ai, advisor=True, base="admin", llm=assistant.llm_status())


@bp.route("/students/<int:student_id>/delete", methods=["POST"])
def student_delete(student_id):
    row = query("SELECT * FROM students WHERE id = ?", (student_id,), one=True)
    if not row:
        abort(404)
    execute("DELETE FROM students WHERE id = ?", (student_id,))
    if row["user_id"]:
        execute("DELETE FROM users WHERE id = ?", (row["user_id"],))
    audit("Xóa sinh viên", row["student_code"])
    commit()
    flash(f"Đã xóa sinh viên {row['student_code']} cùng tài khoản và điểm.", "success")
    return redirect(url_for("admin.students"))


# ----------------------------------------------------------------------------
# GIẢNG VIÊN
# ----------------------------------------------------------------------------
TEACHER_FIELDS = ("teacher_code", "full_name", "degree", "department", "email", "phone")


def _parse_teacher(form, teacher_id=None):
    d = {k: form.get(k, "").strip() for k in TEACHER_FIELDS}
    d["teacher_code"] = d["teacher_code"].upper()
    errors = []
    if not re.fullmatch(r"[A-Z0-9]{3,12}", d["teacher_code"]):
        errors.append("Mã giảng viên gồm 3–12 chữ hoặc số.")
    if not d["full_name"]:
        errors.append("Họ tên không được để trống.")
    if d["email"] and not EMAIL_RE.match(d["email"]):
        errors.append("Email không hợp lệ.")
    if d["phone"] and not PHONE_RE.match(d["phone"]):
        errors.append("Số điện thoại không hợp lệ.")
    if not errors and query("SELECT 1 FROM teachers WHERE teacher_code = ? AND id IS NOT ?",
                            (d["teacher_code"], teacher_id), one=True):
        errors.append("Mã giảng viên đã tồn tại.")
    return d, errors


@bp.route("/teachers")
def teachers():
    cur = current_semester()
    rows = query("SELECT t.*, u.username, u.active AS account_active, "
                 "(SELECT COUNT(*) FROM sections se WHERE se.teacher_id = t.id AND se.semester_id = ?) AS n_sections, "
                 "(SELECT GROUP_CONCAT(code, ', ') FROM classes c WHERE c.advisor_id = t.id) AS advised "
                 "FROM teachers t LEFT JOIN users u ON u.id = t.user_id ORDER BY t.teacher_code", (cur["id"],))
    return render_template("admin/teachers.html", rows=rows, cur=cur)


@bp.route("/teachers/new", methods=["GET", "POST"])
@bp.route("/teachers/<int:teacher_id>/edit", methods=["GET", "POST"])
def teacher_form(teacher_id=None):
    row = query("SELECT * FROM teachers WHERE id = ?", (teacher_id,), one=True) if teacher_id else None
    if teacher_id and not row:
        abort(404)
    data = dict(row) if row else {k: "" for k in TEACHER_FIELDS}
    if request.method == "POST":
        data, errors = _parse_teacher(request.form, teacher_id)
        if errors:
            for e in errors:
                flash(e, "error")
        elif row:
            execute("UPDATE teachers SET teacher_code=?, full_name=?, degree=?, department=?, email=?, phone=? "
                    "WHERE id=?", (*(data[k] for k in TEACHER_FIELDS), teacher_id))
            if row["user_id"]:
                execute("UPDATE users SET full_name = ? WHERE id = ?", (data["full_name"], row["user_id"]))
            audit("Sửa giảng viên", data["teacher_code"])
            commit()
            flash("Đã lưu thông tin giảng viên.", "success")
            return redirect(url_for("admin.teachers"))
        else:
            username = data["teacher_code"].lower()
            if query("SELECT 1 FROM users WHERE username = ?", (username,), one=True):
                flash(f"Tên đăng nhập {username} đã được dùng.", "error")
            else:
                pw = gen_password()
                uid = execute("INSERT INTO users (username, full_name, password_hash, role, must_change) "
                              "VALUES (?,?,?,?,1)", (username, data["full_name"], generate_password_hash(pw), "teacher"))
                execute("INSERT INTO teachers (user_id, teacher_code, full_name, degree, department, email, phone) "
                        "VALUES (?,?,?,?,?,?,?)", (uid, *(data[k] for k in TEACHER_FIELDS)))
                audit("Thêm giảng viên", data["teacher_code"])
                commit()
                return credentials_page("Tài khoản giảng viên mới",
                                        [{"username": username, "password": pw, "full_name": data["full_name"],
                                          "note": "Giảng viên"}])
    return render_template("admin/teacher_form.html", t=data, editing=bool(row), tid=teacher_id)


@bp.route("/teachers/<int:teacher_id>/delete", methods=["POST"])
def teacher_delete(teacher_id):
    row = query("SELECT * FROM teachers WHERE id = ?", (teacher_id,), one=True)
    if not row:
        abort(404)
    execute("DELETE FROM teachers WHERE id = ?", (teacher_id,))
    if row["user_id"]:
        execute("DELETE FROM users WHERE id = ?", (row["user_id"],))
    audit("Xóa giảng viên", row["teacher_code"])
    commit()
    flash("Đã xóa giảng viên. Các lớp học phần của giảng viên này chuyển sang 'Chưa phân công'.", "success")
    return redirect(url_for("admin.teachers"))


# ----------------------------------------------------------------------------
# LỚP SINH HOẠT
# ----------------------------------------------------------------------------
@bp.route("/classes")
def classes():
    rows = query("SELECT c.*, t.full_name AS advisor_name, t.degree AS advisor_degree, "
                 "(SELECT COUNT(*) FROM students s WHERE s.class_id = c.id) AS n FROM classes c "
                 "LEFT JOIN teachers t ON t.id = c.advisor_id ORDER BY c.cohort DESC, c.code")
    return render_template("admin/classes.html", rows=rows)


@bp.route("/classes/new", methods=["GET", "POST"])
@bp.route("/classes/<int:class_id>/edit", methods=["GET", "POST"])
def class_form(class_id=None):
    row = query("SELECT * FROM classes WHERE id = ?", (class_id,), one=True) if class_id else None
    if class_id and not row:
        abort(404)
    data = dict(row) if row else {"code": "", "major": "Công nghệ thông tin", "cohort": date.today().year,
                                  "advisor_id": None}
    if request.method == "POST":
        data = {"code": request.form.get("code", "").strip().upper(), "major": request.form.get("major", "").strip(),
                "cohort": _int(request.form.get("cohort")), "advisor_id": _int(request.form.get("advisor_id"))}
        errors = []
        if not re.fullmatch(r"[A-Z0-9]{3,15}", data["code"]):
            errors.append("Mã lớp gồm 3–15 chữ hoặc số.")
        if not data["major"]:
            errors.append("Ngành không được để trống.")
        if not data["cohort"] or not 2000 <= data["cohort"] <= 2100:
            errors.append("Khóa (năm nhập học) không hợp lệ.")
        if query("SELECT 1 FROM classes WHERE code = ? AND id IS NOT ?", (data["code"], class_id), one=True):
            errors.append("Mã lớp đã tồn tại.")
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            if row:
                execute("UPDATE classes SET code=?, major=?, cohort=?, advisor_id=? WHERE id=?",
                        (data["code"], data["major"], data["cohort"], data["advisor_id"], class_id))
            else:
                execute("INSERT INTO classes (code, major, cohort, advisor_id) VALUES (?,?,?,?)",
                        (data["code"], data["major"], data["cohort"], data["advisor_id"]))
            audit("Lưu lớp sinh hoạt", data["code"])
            commit()
            flash("Đã lưu lớp sinh hoạt.", "success")
            return redirect(url_for("admin.classes"))
    return render_template("admin/class_form.html", c=data, editing=bool(row), teachers=_teachers())


# ----------------------------------------------------------------------------
# MÔN HỌC
# ----------------------------------------------------------------------------
CATEGORIES = ["Đại cương", "Cơ sở ngành", "Chuyên ngành", "Tự chọn"]


@bp.route("/courses")
def courses():
    rows = query("SELECT c.*, COUNT(e.total) AS n, ROUND(AVG(e.total), 2) AS avg, "
                 "ROUND(100.0 * SUM(e.total < ?) / NULLIF(COUNT(e.total), 0), 1) AS fail_rate "
                 "FROM courses c LEFT JOIN sections se ON se.course_id = c.id "
                 "LEFT JOIN enrollments e ON e.section_id = se.id GROUP BY c.id ORDER BY c.code",
                 (grading.PASS_SCORE,))
    return render_template("admin/courses.html", rows=rows)


@bp.route("/courses/new", methods=["GET", "POST"])
@bp.route("/courses/<int:course_id>/edit", methods=["GET", "POST"])
def course_form(course_id=None):
    row = query("SELECT * FROM courses WHERE id = ?", (course_id,), one=True) if course_id else None
    if course_id and not row:
        abort(404)
    data = dict(row) if row else {"code": "", "name": "", "credits": 3, "category": "Cơ sở ngành"}
    if request.method == "POST":
        data = {"code": request.form.get("code", "").strip().upper(), "name": request.form.get("name", "").strip(),
                "credits": _int(request.form.get("credits")), "category": request.form.get("category", "")}
        errors = []
        if not re.fullmatch(r"[A-Z0-9]{3,12}", data["code"]):
            errors.append("Mã môn gồm 3–12 chữ hoặc số.")
        if not data["name"]:
            errors.append("Tên môn không được để trống.")
        if not data["credits"] or not 1 <= data["credits"] <= 10:
            errors.append("Số tín chỉ là số nguyên từ 1 đến 10.")
        if data["category"] not in CATEGORIES:
            errors.append("Nhóm môn không hợp lệ.")
        if query("SELECT 1 FROM courses WHERE code = ? AND id IS NOT ?", (data["code"], course_id), one=True):
            errors.append("Mã môn đã tồn tại.")
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            if row:
                execute("UPDATE courses SET code=?, name=?, credits=?, category=? WHERE id=?",
                        (data["code"], data["name"], data["credits"], data["category"], course_id))
            else:
                execute("INSERT INTO courses (code, name, credits, category) VALUES (?,?,?,?)",
                        (data["code"], data["name"], data["credits"], data["category"]))
            audit("Lưu môn học", data["code"])
            commit()
            flash("Đã lưu môn học.", "success")
            return redirect(url_for("admin.courses"))
    return render_template("admin/course_form.html", c=data, editing=bool(row), categories=CATEGORIES)


@bp.route("/courses/<int:course_id>/delete", methods=["POST"])
def course_delete(course_id):
    row = query("SELECT * FROM courses WHERE id = ?", (course_id,), one=True)
    if not row:
        abort(404)
    if scalar("SELECT COUNT(*) FROM sections WHERE course_id = ?", (course_id,)):
        flash("Môn đã có lớp học phần và điểm nên không xóa được (để bảo toàn bảng điểm).", "error")
    else:
        execute("DELETE FROM courses WHERE id = ?", (course_id,))
        audit("Xóa môn học", row["code"])
        commit()
        flash("Đã xóa môn học.", "success")
    return redirect(url_for("admin.courses"))


# ----------------------------------------------------------------------------
# HỌC KỲ
# ----------------------------------------------------------------------------
@bp.route("/semesters", methods=["GET", "POST"])
def semesters():
    if request.method == "POST":
        if request.form.get("action") == "current":
            sid = _int(request.form.get("semester_id"))
            if query("SELECT 1 FROM semesters WHERE id = ?", (sid,), one=True):
                execute("UPDATE semesters SET is_current = (id = ?)", (sid,))
                audit("Đặt học kỳ hiện tại", str(sid))
                commit()
                flash("Đã đổi học kỳ hiện tại. Dự báo AI áp dụng cho các môn chưa có tổng kết của học kỳ này.", "success")
        else:
            code = request.form.get("code", "").strip()
            start, end = request.form.get("start_date", ""), request.form.get("end_date", "")
            m = SEMESTER_RE.match(code)
            if not m or int(m.group(3)) != int(m.group(2)) + 1:
                flash("Mã học kỳ có dạng HK1 2026-2027 (năm học liên tiếp).", "error")
            elif not start or not end or start >= end:
                flash("Ngày bắt đầu phải trước ngày kết thúc.", "error")
            elif query("SELECT 1 FROM semesters WHERE code = ?", (code,), one=True):
                flash("Học kỳ đã tồn tại.", "error")
            else:
                execute("INSERT INTO semesters (code, start_date, end_date) VALUES (?,?,?)", (code, start, end))
                audit("Thêm học kỳ", code)
                commit()
                flash("Đã thêm học kỳ.", "success")
        return redirect(url_for("admin.semesters"))
    rows = query("SELECT sm.*, (SELECT COUNT(*) FROM sections se WHERE se.semester_id = sm.id) AS n_sections "
                 "FROM semesters sm ORDER BY start_date DESC")
    return render_template("admin/semesters.html", rows=rows)


# ----------------------------------------------------------------------------
# LỚP HỌC PHẦN
# ----------------------------------------------------------------------------
@bp.route("/sections")
def sections():
    cur = current_semester()
    sem_id = _int(request.args.get("semester"), cur["id"])
    q = request.args.get("q", "").strip()
    sql = SECTION_SQL + " WHERE se.semester_id = ?"
    params = [sem_id]
    if q:
        sql += " AND (se.code LIKE ? OR c.name LIKE ? OR t.full_name LIKE ? OR cl.code LIKE ?)"
        params += [f"%{q}%"] * 4
    rows = query(sql + " ORDER BY cl.code, c.code", tuple(params))
    return render_template("admin/sections.html", rows=rows, sems=all_semesters(), sem_id=sem_id, q=q)


def _section_code(course_id, semester_id):
    c = query("SELECT code FROM courses WHERE id = ?", (course_id,), one=True)
    s = query("SELECT code FROM semesters WHERE id = ?", (semester_id,), one=True)
    tag = s["code"].split(" ")[1][2:4] + s["code"][2]
    n = 1
    while query("SELECT 1 FROM sections WHERE code = ?", (f"{c['code']}.{tag}.{n:02d}",), one=True):
        n += 1
    return f"{c['code']}.{tag}.{n:02d}"


@bp.route("/sections/new", methods=["GET", "POST"])
@bp.route("/sections/<int:section_id>/edit", methods=["GET", "POST"])
def section_form(section_id=None):
    row = query("SELECT * FROM sections WHERE id = ?", (section_id,), one=True) if section_id else None
    if section_id and not row:
        abort(404)
    data = dict(row) if row else {"code": "", "course_id": None, "semester_id": current_semester()["id"],
                                  "teacher_id": None, "class_id": _int(request.args.get("class_id")), "capacity": 60}
    if request.method == "POST":
        data = {"code": request.form.get("code", "").strip().upper(),
                "course_id": _int(request.form.get("course_id")), "semester_id": _int(request.form.get("semester_id")),
                "teacher_id": _int(request.form.get("teacher_id")), "class_id": _int(request.form.get("class_id")),
                "capacity": _int(request.form.get("capacity"), 60)}
        errors = []
        if not data["course_id"] or not query("SELECT 1 FROM courses WHERE id = ?", (data["course_id"],), one=True):
            errors.append("Hãy chọn môn học.")
        if not data["semester_id"] or not query("SELECT 1 FROM semesters WHERE id = ?", (data["semester_id"],), one=True):
            errors.append("Hãy chọn học kỳ.")
        if not 5 <= (data["capacity"] or 0) <= 300:
            errors.append("Sĩ số tối đa từ 5 đến 300.")
        if data["code"] and not re.fullmatch(r"[A-Z0-9.\-]{4,30}", data["code"]):
            errors.append("Mã lớp học phần chỉ gồm chữ, số, dấu chấm, gạch ngang.")
        if not errors and not data["code"]:
            data["code"] = _section_code(data["course_id"], data["semester_id"])
        if not errors and query("SELECT 1 FROM sections WHERE code = ? AND id IS NOT ?", (data["code"], section_id), one=True):
            errors.append("Mã lớp học phần đã tồn tại.")
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            vals = (data["code"], data["course_id"], data["semester_id"], data["teacher_id"], data["class_id"],
                    data["capacity"])
            if row:
                execute("UPDATE sections SET code=?, course_id=?, semester_id=?, teacher_id=?, class_id=?, capacity=? "
                        "WHERE id=?", (*vals, section_id))
                new_id = section_id
            else:
                new_id = execute("INSERT INTO sections (code, course_id, semester_id, teacher_id, class_id, capacity) "
                                 "VALUES (?,?,?,?,?,?)", vals)
            audit("Lưu lớp học phần", data["code"])
            commit()
            flash("Đã lưu lớp học phần.", "success")
            return redirect(url_for("admin.section_detail", section_id=new_id))
    return render_template("admin/section_form.html", s=data, editing=bool(row),
                           courses=query("SELECT * FROM courses ORDER BY code"), sems=all_semesters(),
                           teachers=_teachers(), classes=_classes())


@bp.route("/sections/<int:section_id>")
def section_detail(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    slots = schedule_rows("sc.section_id = ?", (section_id,))
    return render_template("admin/section_detail.html", s=s, roster=section_roster(section_id), slots=slots,
                           periods=list(range(1, 13)))


@bp.route("/sections/<int:section_id>/enroll", methods=["POST"])
def section_enroll(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    if s["grade_status"] == "locked":
        abort(400, "Lớp học phần đã khóa điểm, không thể thay đổi danh sách.")
    added = 0
    if request.form.get("mode") == "class" and s["class_id"]:
        ids = [r["id"] for r in query("SELECT id FROM students WHERE class_id = ? AND status = 'Đang học'",
                                      (s["class_id"],))]
    else:
        code = request.form.get("student_code", "").strip().upper()
        r = query("SELECT id FROM students WHERE student_code = ?", (code,), one=True)
        if not r:
            flash(f"Không tìm thấy sinh viên mã {code}.", "error")
            return redirect(url_for("admin.section_detail", section_id=section_id))
        ids = [r["id"]]
    for sid in ids:
        if s["n_students"] + added >= s["capacity"]:
            flash("Lớp học phần đã đủ sĩ số tối đa.", "error")
            break
        try:
            execute("INSERT INTO enrollments (section_id, student_id) VALUES (?,?)", (section_id, sid))
            added += 1
        except sqlite3.IntegrityError:
            pass
    audit("Thêm sinh viên vào lớp học phần", f"{s['code']}: {added}")
    commit()
    flash(f"Đã thêm {added} sinh viên vào lớp.", "success")
    return redirect(url_for("admin.section_detail", section_id=section_id))


@bp.route("/sections/<int:section_id>/unenroll/<int:enrollment_id>", methods=["POST"])
def section_unenroll(section_id, enrollment_id):
    e = query("SELECT * FROM enrollments WHERE id = ? AND section_id = ?", (enrollment_id, section_id), one=True)
    if not e:
        abort(404)
    if e["total"] is not None:
        flash("Sinh viên đã có điểm tổng kết nên không thể rút khỏi lớp.", "error")
    else:
        execute("DELETE FROM enrollments WHERE id = ?", (enrollment_id,))
        audit("Rút sinh viên khỏi lớp học phần", f"enrollment {enrollment_id}")
        commit()
        flash("Đã rút sinh viên khỏi lớp học phần.", "success")
    return redirect(url_for("admin.section_detail", section_id=section_id))


@bp.route("/sections/<int:section_id>/schedule", methods=["POST"])
def section_schedule(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    if request.form.get("delete"):
        execute("DELETE FROM schedule WHERE id = ? AND section_id = ?", (_int(request.form.get("delete")), section_id))
        audit("Xóa buổi học", s["code"])
        commit()
        flash("Đã xóa buổi học khỏi thời khóa biểu.", "success")
        return redirect(url_for("admin.section_detail", section_id=section_id))
    wd, sp, ep = (_int(request.form.get(k)) for k in ("weekday", "start_period", "end_period"))
    room = request.form.get("room", "").strip().upper()
    edit_id = _int(request.form.get("edit"))
    old = query("SELECT * FROM schedule WHERE id = ? AND section_id = ?", (edit_id, section_id), one=True) \
        if edit_id else None
    if edit_id and not old:
        abort(404)
    errors = []
    if wd not in WEEKDAYS or not sp or not ep or not 1 <= sp <= ep <= 12:
        errors.append("Thứ hoặc tiết học không hợp lệ (tiết bắt đầu ≤ tiết kết thúc, 1–12).")
    if not room:
        errors.append("Hãy nhập phòng học.")
    if old and wd != old["weekday"] and scalar(
            "SELECT COUNT(*) FROM schedule_changes WHERE schedule_id = ? AND original_date >= date('now','localtime')",
            (edit_id,)):
        errors.append("Buổi này đang có thay đổi theo ngày (dạy thay/nghỉ) sắp tới. Hủy các thay đổi đó "
                      "trước khi đổi sang thứ khác.")
    if not errors:
        errors = find_conflicts(s, wd, sp, ep, room, ignore_id=edit_id)
    if errors:
        for e in errors:
            flash(e, "error")
    elif old:
        execute("UPDATE schedule SET weekday = ?, start_period = ?, end_period = ?, room = ? WHERE id = ?",
                (wd, sp, ep, room, edit_id))
        audit("Sửa buổi học cố định", f"{s['code']}: {WEEKDAYS[old['weekday']]} tiết {old['start_period']}-"
              f"{old['end_period']} {old['room']} -> {WEEKDAYS[wd]} tiết {sp}-{ep} {room}")
        if request.form.get("notify"):
            execute("INSERT INTO announcements (title, body, audience, author_id) VALUES (?,?,?,?)",
                    (f"Lớp {s['code']}: đổi lịch học cố định",
                     f"Từ nay, buổi {WEEKDAYS[old['weekday']]} tiết {old['start_period']}-{old['end_period']} "
                     f"phòng {old['room']} chuyển sang {WEEKDAYS[wd]} tiết {sp}-{ep} phòng {room}.",
                     f"section:{section_id}", g.user["id"]))
        commit()
        flash("Đã cập nhật buổi học cố định, không trùng lịch.", "success")
    else:
        execute("INSERT INTO schedule (section_id, weekday, start_period, end_period, room) VALUES (?,?,?,?,?)",
                (section_id, wd, sp, ep, room))
        audit("Thêm buổi học", f"{s['code']} {WEEKDAYS[wd]} tiết {sp}-{ep} {room}")
        commit()
        flash("Đã thêm buổi học, không trùng lịch.", "success")
    return redirect(url_for("admin.section_detail", section_id=section_id))


@bp.route("/sections/<int:section_id>/status", methods=["POST"])
def section_status(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    action = request.form.get("action")
    new = {"lock": "locked", "reopen": "open"}.get(action)
    if not new:
        abort(400)
    if new == "locked" and s["n_done"] < s["n_students"]:
        flash("Chưa thể khóa: còn sinh viên chưa đủ 3 cột điểm.", "error")
    else:
        execute("UPDATE sections SET grade_status = ? WHERE id = ?", (new, section_id))
        audit("Đổi trạng thái bảng điểm", f"{s['code']} -> {new}")
        commit()
        flash("Đã khóa bảng điểm." if new == "locked" else "Đã mở lại bảng điểm cho giảng viên chỉnh sửa.", "success")
    return redirect(request.referrer or url_for("admin.section_detail", section_id=section_id))


@bp.route("/sections/<int:section_id>/grades", methods=["GET", "POST"])
def section_grades(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    values = None
    if request.method == "POST":
        if s["grade_status"] == "locked":
            abort(400, "Bảng điểm đã khóa. Mở lại trước khi sửa.")
        ok, res, values = gradesheet_save(s, request.form)
        if ok:
            flash(f"Đã lưu điểm ({res} sinh viên thay đổi).", "success")
            return redirect(url_for("admin.section_grades", section_id=section_id))
        for e in res[:12]:
            flash(e, "error")
    return render_template("shared/gradesheet.html", s=s, roster=section_roster(section_id), values=values,
                           absence=att_mod.section_summary(s)[0],
                           editable=s["grade_status"] != "locked", base="admin")


@bp.route("/sections/<int:section_id>/export.csv")
def section_export(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    return gradesheet_export(s)


@bp.route("/sections/<int:section_id>/import", methods=["POST"])
def section_import(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    if s["grade_status"] == "locked":
        abort(400, "Bảng điểm đã khóa.")
    ok, msgs = gradesheet_import(s)
    for m in msgs:
        flash(m, "success" if ok else "error")
    return redirect(url_for("admin.section_grades", section_id=section_id))


@bp.route("/sections/<int:section_id>/delete", methods=["POST"])
def section_delete(section_id):
    s = get_section(section_id)
    if not s:
        abort(404)
    if s["n_done"]:
        flash("Lớp học phần đã có điểm tổng kết nên không xóa được.", "error")
        return redirect(url_for("admin.section_detail", section_id=section_id))
    execute("DELETE FROM sections WHERE id = ?", (section_id,))
    audit("Xóa lớp học phần", s["code"])
    commit()
    flash("Đã xóa lớp học phần.", "success")
    return redirect(url_for("admin.sections"))


# ----------------------------------------------------------------------------
# THỜI KHÓA BIỂU
# ----------------------------------------------------------------------------
@bp.route("/schedule")
def schedule():
    cur = current_semester()
    sem_id = _int(request.args.get("semester"), cur["id"])
    sem = query("SELECT * FROM semesters WHERE id = ?", (sem_id,), one=True) or cur
    weeks, week = tt_mod.pick_week(sem, _int(request.args.get("week")))
    mode = request.args.get("by", "class")
    classes, teachers = _classes(), _teachers()
    target = _int(request.args.get("id"))
    sessions = []
    if mode == "teacher":
        target = target or (teachers[0]["id"] if teachers else None)
        if week and target:
            sessions = tt_mod.teacher_sessions(target, week["start"], week["end"])
    else:
        mode = "class"
        target = target or (classes[0]["id"] if classes else None)
        if week and target:
            sessions = tt_mod.sessions_between(week["start"], week["end"], "se.class_id = ?", (target,))
    return render_template("admin/schedule.html", sessions=sessions, tt=tt_mod.build_week(sessions, week),
                           sems=all_semesters(), sem_id=sem["id"], mode=mode, target=target, classes=classes,
                           teachers=teachers, weeks=weeks, week=week, today_wd=today_weekday(),
                           week_changes=tt_mod.week_changes(sessions),
                           nav_args={"semester": sem["id"], "by": mode, "id": target})


@bp.route("/schedule/changes")
def schedule_changes():
    scope = request.args.get("scope", "upcoming")
    today = date.today().isoformat()
    if scope == "all":
        rows = tt_mod.changes("se.semester_id = ?", (current_semester()["id"],))
    else:
        scope = "upcoming"
        rows = tt_mod.changes("(ch.original_date >= ? OR ch.makeup_date >= ?)", (today, today))
    return render_template("admin/schedule_changes.html", rows=rows, scope=scope, teachers=_teachers())


@bp.route("/schedule/absence")
def schedule_absence():
    """Giảng viên vắng: liệt kê các buổi dạy bị ảnh hưởng trong khoảng ngày để xử lý từng buổi."""
    teachers = _teachers()
    tid = _int(request.args.get("teacher_id"))
    today = date.today()
    try:
        d1 = tt_mod.to_date(request.args.get("from") or today.isoformat())
        d2 = tt_mod.to_date(request.args.get("to") or (d1 + timedelta(days=6)).isoformat())
    except ValueError:
        abort(400, "Ngày không hợp lệ.")
    sessions = []
    if tid:
        if d2 < d1:
            flash("Ngày kết thúc phải sau ngày bắt đầu.", "error")
        elif (d2 - d1).days > 60:
            flash("Chỉ xem tối đa 60 ngày mỗi lần.", "error")
        else:
            sessions = tt_mod.sessions_between(d1, d2, "se.teacher_id = ?", (tid,))
            sessions = [x for x in sessions if x["status"] != "makeup"]
    return render_template("admin/schedule_absence.html", teachers=teachers, tid=tid, d1=d1, d2=d2,
                           sessions=sessions)


@bp.route("/schedule/change", methods=["GET", "POST"])
def schedule_change():
    sid = _int(request.values.get("schedule_id"))
    slot = (tt_mod.schedule_rows("sc.id = ?", (sid,)) or [None])[0] if sid else None
    if not slot:
        abort(404)
    sem = query("SELECT * FROM semesters WHERE id = ?", (slot["semester_id"],), one=True)
    existing = {r["original_date"]: r for r in query("SELECT * FROM schedule_changes WHERE schedule_id = ?", (sid,))}
    pending = {k for k, r in existing.items() if r["kind"] == "cancel" and not r["makeup_date"]}   # nghỉ, chưa xếp bù
    taken = set(existing) - pending
    dates = [d for d in tt_mod.slot_dates(slot["weekday"], sem, date.today() - timedelta(days=14))
             if d.isoformat() not in taken]
    for k in pending:
        if tt_mod.to_date(k) not in dates:
            dates.append(tt_mod.to_date(k))
    dates.sort()
    nxt = request.values.get("next", "")
    upcoming = [d for d in dates if d >= date.today()] or dates
    form = {"date": request.values.get("date", upcoming[0].isoformat() if upcoming else ""),
            "kind": "makeup" if request.values.get("date") in pending else "substitute",
            "substitute_id": None, "makeup_date": "", "makeup_start": slot["start_period"],
            "makeup_end": slot["end_period"], "makeup_room": slot["room"], "reason": "", "notify": True}
    if request.method == "POST":
        form.update({k: request.form.get(k, "").strip() for k in
                     ("date", "kind", "makeup_date", "makeup_room", "reason")})
        form.update(substitute_id=_int(request.form.get("substitute_id")),
                    makeup_start=_int(request.form.get("makeup_start")), makeup_end=_int(request.form.get("makeup_end")),
                    notify=bool(request.form.get("notify")))
        form["makeup_room"] = form["makeup_room"].upper()
        errors = []
        try:
            d = tt_mod.to_date(form["date"])
        except ValueError:
            d = None
            errors.append("Hãy chọn ngày của buổi học bị ảnh hưởng.")
        if d and (tt_mod.weekday_of(d) != slot["weekday"] or
                  not tt_mod.to_date(sem["start_date"]) <= d <= tt_mod.to_date(sem["end_date"])):
            errors.append(f"Ngày {d:%d/%m/%Y} không phải buổi {WEEKDAYS[slot['weekday']]} trong học kỳ {sem['code']}.")
        if d and d.isoformat() in taken:
            errors.append("Buổi này đã có thay đổi. Hủy thay đổi cũ trước nếu muốn xử lý lại.")
        if d and d.isoformat() in pending and form["kind"] != "makeup":
            errors.append("Buổi này đã báo nghỉ; chỉ có thể xếp lịch dạy bù (chọn 'Nghỉ và dạy bù').")
        if not form["reason"]:
            errors.append("Hãy ghi lý do (ví dụ: giảng viên ốm, đi công tác).")
        if form["kind"] not in ("substitute", "makeup", "cancel"):
            errors.append("Hãy chọn cách xử lý.")
        sub = md = None
        if not errors and form["kind"] == "substitute":
            sub = query("SELECT * FROM teachers WHERE id = ?", (form["substitute_id"],), one=True)
            if not sub or sub["id"] == slot["teacher_id"]:
                errors.append("Hãy chọn giảng viên dạy thay (khác giảng viên phụ trách).")
            else:
                errors += tt_mod.conflicts_on(d, slot["start_period"], slot["end_period"], teacher_id=sub["id"],
                                              ignore=(slot["id"], d))
        if not errors and form["kind"] == "makeup":
            ms, me = form["makeup_start"], form["makeup_end"]
            try:
                md = tt_mod.to_date(form["makeup_date"])
            except ValueError:
                errors.append("Hãy chọn ngày dạy bù.")
            if md and not tt_mod.to_date(sem["start_date"]) <= md <= tt_mod.to_date(sem["end_date"]):
                errors.append(f"Ngày dạy bù phải nằm trong học kỳ ({tt_mod.to_date(sem['start_date']):%d/%m/%Y} – "
                              f"{tt_mod.to_date(sem['end_date']):%d/%m/%Y}).")
            if md and md == d and ms == slot["start_period"]:
                errors.append("Buổi dạy bù trùng đúng buổi bị nghỉ.")
            if not ms or not me or not 1 <= ms <= me <= 12:
                errors.append("Tiết dạy bù không hợp lệ.")
            if not form["makeup_room"]:
                errors.append("Hãy nhập phòng dạy bù.")
            if not errors:
                errors += tt_mod.conflicts_on(md, ms, me, room=form["makeup_room"], teacher_id=slot["teacher_id"],
                                              class_id=slot["class_id"], ignore=(slot["id"], d))
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            kind = "substitute" if form["kind"] == "substitute" else "cancel"
            mk = (md.isoformat(), form["makeup_start"], form["makeup_end"], form["makeup_room"]) \
                if form["kind"] == "makeup" else (None, None, None, None)
            adding_makeup = d.isoformat() in pending
            if adding_makeup:
                execute("UPDATE schedule_changes SET makeup_date = ?, makeup_start = ?, makeup_end = ?, makeup_room = ?, "
                        "reason = ? WHERE id = ?", (*mk, form["reason"][:300], existing[d.isoformat()]["id"]))
            else:
                execute("INSERT INTO schedule_changes (schedule_id, original_date, kind, substitute_id, makeup_date, "
                        "makeup_start, makeup_end, makeup_room, reason, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (slot["id"], d.isoformat(), kind, sub["id"] if sub else None, *mk, form["reason"][:300],
                         g.user["id"]))
            when = f"{tt_mod.date_label(d)}, tiết {slot['start_period']}-{slot['end_period']} ({slot['time_text']})"
            if adding_makeup:
                title = f"Lớp {slot['section_code']}: lịch dạy bù cho buổi nghỉ ngày {d:%d/%m}"
                body = (f"Buổi {slot['course_name']} {when} đã nghỉ sẽ được học bù vào {tt_mod.date_label(md)}, "
                        f"tiết {form['makeup_start']}-{form['makeup_end']}, phòng {form['makeup_room']}.")
            elif kind == "substitute":
                title = f"Lớp {slot['section_code']}: dạy thay ngày {d:%d/%m}"
                body = (f"Buổi {slot['course_name']} {when}, phòng {slot['room']} vẫn học bình thường, do "
                        f"{tt_mod.teacher_label(sub['degree'], sub['full_name'])} dạy thay. Lý do: {form['reason']}.")
            elif md:
                title = f"Lớp {slot['section_code']}: nghỉ ngày {d:%d/%m}, dạy bù ngày {md:%d/%m}"
                body = (f"Buổi {slot['course_name']} {when} nghỉ. Lý do: {form['reason']}. Học bù vào "
                        f"{tt_mod.date_label(md)}, tiết {form['makeup_start']}-{form['makeup_end']}, phòng {form['makeup_room']}.")
            else:
                title = f"Lớp {slot['section_code']}: nghỉ học ngày {d:%d/%m}"
                body = (f"Buổi {slot['course_name']} {when} nghỉ. Lý do: {form['reason']}. "
                        "Lịch học bù sẽ được thông báo sau.")
            if form["notify"]:
                execute("INSERT INTO announcements (title, body, audience, author_id) VALUES (?,?,?,?)",
                        (title, body, f"section:{slot['section_id']}", g.user["id"]))
            audit("Thay đổi lịch dạy", title)
            commit()
            flash(f"Đã lưu: {title}." + (" Sinh viên và giảng viên đã được thông báo." if form["notify"] else ""),
                  "success")
            return redirect(nxt if is_safe_next(nxt) else url_for("admin.schedule_changes"))
    d_sel = None
    try:
        d_sel = tt_mod.to_date(form["date"]) if form["date"] else None
    except ValueError:
        pass
    teachers = tt_mod.available_teachers(d_sel, slot["start_period"], slot["end_period"],
                                         exclude_id=slot["teacher_id"]) if d_sel else []
    dept = query("SELECT department FROM teachers WHERE id = ?", (slot["teacher_id"],), one=True)
    dept = dept["department"] if dept else None
    teachers.sort(key=lambda t: (not t["free"], t["department"] != dept, t["full_name"]))
    return render_template("admin/schedule_change_form.html", slot=slot, sem=sem, dates=dates, form=form, pending=pending,
                           teachers=teachers, d_sel=d_sel, nxt=nxt, periods=list(range(1, 13)),
                           history=tt_mod.changes("ch.schedule_id = ?", (sid,)), dept=dept)


@bp.route("/schedule/change/<int:change_id>/delete", methods=["POST"])
def schedule_change_delete(change_id):
    rows = tt_mod.changes("ch.id = ?", (change_id,))
    if not rows:
        abort(404)
    c = rows[0]
    execute("DELETE FROM schedule_changes WHERE id = ?", (change_id,))
    if c["date"] >= date.today():
        execute("INSERT INTO announcements (title, body, audience, author_id) VALUES (?,?,?,?)",
                (f"Lớp {c['section_code']}: học bình thường ngày {c['date']:%d/%m}",
                 f"Hủy thay đổi trước đó ({c['kind_label'].lower()}). Buổi {c['course_name']} "
                 f"{tt_mod.date_label(c['date'])}, tiết {c['start_period']}-{c['end_period']}, phòng {c['room']} "
                 f"học bình thường với {c['teacher_label']}.", f"section:{c['section_id']}", g.user["id"]))
    audit("Hủy thay đổi lịch dạy", f"{c['section_code']} {c['original_date']}")
    commit()
    flash("Đã hủy thay đổi; buổi học trở lại như thời khóa biểu cố định.", "success")
    nxt = request.form.get("next", "")
    return redirect(nxt if is_safe_next(nxt) else url_for("admin.schedule_changes"))


# ----------------------------------------------------------------------------
# CẢNH BÁO HỌC TẬP
# ----------------------------------------------------------------------------
@bp.route("/alerts")
def alerts():
    status = request.args.get("status", "open")
    source = request.args.get("source", "")
    cls = _int(request.args.get("class_id"))
    sql = ("SELECT a.*, s.full_name, s.student_code, s.id AS sid, cl.code AS class_code, c.name AS course_name, "
           "u.full_name AS creator FROM alerts a JOIN students s ON s.id = a.student_id "
           "JOIN classes cl ON cl.id = s.class_id LEFT JOIN sections se ON se.id = a.section_id "
           "LEFT JOIN courses c ON c.id = se.course_id LEFT JOIN users u ON u.id = a.created_by")
    where, params = [], []
    if status == "open":
        where.append("a.status != 'resolved'")
    elif status in ("new", "in_progress", "resolved"):
        where.append("a.status = ?")
        params.append(status)
    if source in ("ai", "teacher"):
        where.append("a.source = ?")
        params.append(source)
    if cls:
        where.append("s.class_id = ?")
        params.append(cls)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY CASE a.status WHEN 'new' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, a.created_at DESC"
    rows, pg = paginate(sql, tuple(params), get_page(), per_page=20)
    return render_template("admin/alerts.html", rows=rows, pg=pg, status=status, source=source, cls=cls,
                           classes=_classes(), args={"status": status, "source": source, "class_id": cls or ""})


@bp.route("/alerts/scan", methods=["POST"])
def alerts_scan():
    n = predictor.scan_alerts(g.user["id"])
    audit("Quét cảnh báo AI", f"{n} cảnh báo mới")
    commit()
    flash(f"Đã quét dự báo của học kỳ hiện tại: {n} cảnh báo mới." if n else
          "Không có cảnh báo mới: các môn rủi ro cao đều đã có cảnh báo đang mở.", "success")
    return redirect(url_for("admin.alerts"))


@bp.route("/alerts/<int:alert_id>", methods=["POST"])
def alert_update(alert_id):
    a = query("SELECT * FROM alerts WHERE id = ?", (alert_id,), one=True)
    if not a:
        abort(404)
    status = request.form.get("status")
    if status not in ("new", "in_progress", "resolved"):
        abort(400)
    execute("UPDATE alerts SET status = ?, handled_note = ?, updated_at = datetime('now','localtime') WHERE id = ?",
            (status, request.form.get("note", "").strip()[:500] or a["handled_note"], alert_id))
    audit("Xử lý cảnh báo", f"#{alert_id} -> {status}")
    commit()
    flash("Đã cập nhật cảnh báo.", "success")
    return redirect(request.referrer or url_for("admin.alerts"))


# ----------------------------------------------------------------------------
# MÔ HÌNH AI
# ----------------------------------------------------------------------------
@bp.route("/ai", methods=["GET", "POST"])
def ai_model():
    if request.method == "POST":
        actions = request.form.getlist("action")
        action = "test_llm" if "test_llm" in actions else request.form.get("action")
        if action == "train":
            if not predictor.sklearn_available():
                flash("Máy chủ chưa cài scikit-learn: chạy 'pip install -r requirements.txt' rồi thử lại.", "error")
            else:
                try:
                    v, m = predictor.train(get_db(), current_app.config["MODEL_DIR"])
                    audit("Huấn luyện mô hình", f"v{v}, MAE {m['mae']}")
                    commit()
                    flash(f"Đã huấn luyện mô hình v{v}: sai số trung bình {m['mae']} điểm "
                          f"(mốc so sánh {m['baseline_mae']}).", "success")
                except ValueError as exc:
                    flash(str(exc), "error")
        elif action == "test_llm":
            ok, msg = assistant.test_connection()
            assistant.log_ai("connection_test", "ok" if ok else "error")
            commit()
            flash(msg, "success" if ok else "error")
        elif action == "settings":
            set_setting("llm_enabled", "1" if request.form.get("llm_enabled") else "0")
            limit = _int(request.form.get("chat_daily_limit"), 40)
            set_setting("chat_daily_limit", str(min(max(limit, 0), 500)))
            audit("Cấu hình trợ lý AI")
            commit()
            flash("Đã lưu cấu hình trợ lý AI.", "success")
        elif action == "activate":
            rid = _int(request.form.get("run_id"))
            if query("SELECT 1 FROM model_runs WHERE id = ?", (rid,), one=True):
                execute("UPDATE model_runs SET active = (id = ?)", (rid,))
                audit("Kích hoạt phiên bản mô hình", str(rid))
                commit()
                flash("Đã chuyển sang phiên bản mô hình được chọn.", "success")
        return redirect(url_for("admin.ai_model"))
    runs = []
    for r in query("SELECT * FROM model_runs ORDER BY id DESC LIMIT 10"):
        d = dict(r)
        d["metrics"] = json.loads(d["metrics"])
        runs.append(d)
    usage = query("SELECT feature, status, COUNT(*) n FROM ai_logs WHERE created_at >= datetime('now','-30 days') "
                  "GROUP BY feature, status ORDER BY feature, status")
    return render_template("admin/ai_model.html", run=predictor.active_run(), runs=runs, usage=usage,
                           llm=assistant.llm_status(), sklearn=predictor.sklearn_available(),
                           features=predictor.FEATURES, chat_limit=get_setting("chat_daily_limit"))


# ----------------------------------------------------------------------------
# THÔNG BÁO
# ----------------------------------------------------------------------------
@bp.route("/announcements", methods=["GET", "POST"])
def announcements():
    if request.method == "POST":
        if request.form.get("delete"):
            execute("DELETE FROM announcements WHERE id = ?", (_int(request.form.get("delete")),))
            audit("Xóa thông báo")
            commit()
            flash("Đã xóa thông báo.", "success")
            return redirect(url_for("admin.announcements"))
        title = request.form.get("title", "").strip()[:150]
        body = request.form.get("body", "").strip()[:3000]
        audience = request.form.get("audience", "all")
        valid = {"all", "student", "teacher"} | {f"class:{c['id']}" for c in _classes()}
        if audience not in valid:
            flash("Đối tượng nhận không hợp lệ.", "error")
        elif not title or not body:
            flash("Hãy nhập tiêu đề và nội dung.", "error")
        else:
            execute("INSERT INTO announcements (title, body, audience, author_id, pinned) VALUES (?,?,?,?,?)",
                    (title, body, audience, g.user["id"], 1 if request.form.get("pinned") else 0))
            audit("Đăng thông báo", title)
            commit()
            flash("Đã đăng thông báo.", "success")
            return redirect(url_for("admin.announcements"))
    items = query("SELECT a.*, u.full_name AS author_name FROM announcements a LEFT JOIN users u ON u.id = a.author_id "
                  "ORDER BY a.pinned DESC, a.created_at DESC LIMIT 60")
    return render_template("admin/announcements.html", items=items, classes=_classes())


# ----------------------------------------------------------------------------
# TÀI KHOẢN
# ----------------------------------------------------------------------------
@bp.route("/accounts")
def accounts():
    q = request.args.get("q", "").strip()
    role_f = request.args.get("role", "")
    sql = ("SELECT u.*, s.student_code, t.teacher_code FROM users u LEFT JOIN students s ON s.user_id = u.id "
           "LEFT JOIN teachers t ON t.user_id = u.id")
    where, params = [], []
    if q:
        where.append("(u.username LIKE ? OR u.full_name LIKE ?)")
        params += [f"%{q}%"] * 2
    if role_f in ("admin", "teacher", "student"):
        where.append("u.role = ?")
        params.append(role_f)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY CASE u.role WHEN 'admin' THEN 0 WHEN 'teacher' THEN 1 ELSE 2 END, u.username"
    rows, pg = paginate(sql, tuple(params), get_page(), per_page=20)
    missing = scalar("SELECT COUNT(*) FROM students WHERE user_id IS NULL")
    return render_template("admin/accounts.html", rows=rows, pg=pg, q=q, role_f=role_f, missing=missing,
                           args={"q": q, "role": role_f})


def _create_student_account(student):
    username, pw = student["student_code"].lower(), gen_password()
    uid = execute("INSERT INTO users (username, full_name, password_hash, role, must_change) VALUES (?,?,?,?,1)",
                  (username, student["full_name"], generate_password_hash(pw), "student"))
    execute("UPDATE students SET user_id = ? WHERE id = ?", (uid, student["id"]))
    return {"username": username, "password": pw, "full_name": student["full_name"], "note": student["student_code"]}


@bp.route("/accounts/student/<int:student_id>", methods=["POST"])
def account_student(student_id):
    s = query("SELECT * FROM students WHERE id = ?", (student_id,), one=True)
    if not s:
        abort(404)
    if s["user_id"]:
        flash("Sinh viên đã có tài khoản.", "error")
        return redirect(url_for("admin.student_detail", student_id=student_id))
    try:
        cred = _create_student_account(s)
    except sqlite3.IntegrityError:
        get_db().rollback()
        flash("Tên đăng nhập trùng với tài khoản khác.", "error")
        return redirect(url_for("admin.student_detail", student_id=student_id))
    audit("Tạo tài khoản sinh viên", s["student_code"])
    commit()
    return credentials_page(f"Tài khoản của {s['full_name']}", [cred])


@bp.route("/accounts/students/bulk", methods=["POST"])
def account_bulk():
    creds, skipped = [], []
    for s in query("SELECT * FROM students WHERE user_id IS NULL ORDER BY student_code"):
        try:
            creds.append(_create_student_account(s))
        except sqlite3.IntegrityError:
            skipped.append(s["student_code"])
    audit("Tạo tài khoản sinh viên hàng loạt", f"{len(creds)} tài khoản")
    commit()
    if not creds:
        flash("Tất cả sinh viên đều đã có tài khoản.", "success")
        return redirect(url_for("admin.accounts"))
    return credentials_page(f"Đã tạo {len(creds)} tài khoản sinh viên", creds,
                            f"Bỏ qua do trùng tên đăng nhập: {', '.join(skipped)}" if skipped else "")


@bp.route("/accounts/admin", methods=["POST"])
def account_admin():
    username = request.form.get("username", "").strip().lower()
    full_name = request.form.get("full_name", "").strip()
    if not USERNAME_RE.match(username) or not full_name:
        flash("Tên đăng nhập 3–30 ký tự (chữ thường, số, . _ -) và họ tên không được trống.", "error")
        return redirect(url_for("admin.accounts"))
    if query("SELECT 1 FROM users WHERE username = ?", (username,), one=True):
        flash("Tên đăng nhập đã tồn tại.", "error")
        return redirect(url_for("admin.accounts"))
    pw = gen_password()
    execute("INSERT INTO users (username, full_name, password_hash, role, must_change) VALUES (?,?,?,?,1)",
            (username, full_name, generate_password_hash(pw), "admin"))
    audit("Tạo tài khoản Phòng đào tạo", username)
    commit()
    return credentials_page("Tài khoản Phòng đào tạo mới",
                            [{"username": username, "password": pw, "full_name": full_name, "note": "Phòng đào tạo"}])


def _other_admins(uid):
    return scalar("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1 AND id != ?", (uid,))


@bp.route("/accounts/<int:user_id>/<action>", methods=["POST"])
def account_action(user_id, action):
    u = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
    if not u:
        abort(404)
    if action == "reset":
        pw = gen_password()
        execute("UPDATE users SET password_hash = ?, must_change = 1 WHERE id = ?", (generate_password_hash(pw), user_id))
        audit("Đặt lại mật khẩu", u["username"])
        commit()
        return credentials_page(f"Mật khẩu mới của {u['username']}",
                                [{"username": u["username"], "password": pw, "full_name": u["full_name"], "note": ""}])
    if action not in ("toggle", "delete"):
        abort(404)
    if u["id"] == g.user["id"]:
        flash("Không thể khóa hoặc xóa chính tài khoản đang đăng nhập.", "error")
    elif u["role"] == "admin" and u["active"] and _other_admins(user_id) == 0:
        flash("Phải giữ lại ít nhất một tài khoản Phòng đào tạo đang hoạt động.", "error")
    elif action == "toggle":
        execute("UPDATE users SET active = 1 - active WHERE id = ?", (user_id,))
        audit("Khóa/mở tài khoản", u["username"])
        commit()
        flash("Đã khóa tài khoản." if u["active"] else "Đã mở khóa tài khoản.", "success")
    else:
        execute("DELETE FROM users WHERE id = ?", (user_id,))
        audit("Xóa tài khoản", u["username"])
        commit()
        flash("Đã xóa tài khoản (hồ sơ sinh viên/giảng viên vẫn được giữ).", "success")
    return redirect(request.referrer or url_for("admin.accounts"))


# ----------------------------------------------------------------------------
# GIAO DIỆN THEO MÙA LỄ
# ----------------------------------------------------------------------------
RULES = [  # (khóa, nhãn, nhỏ nhất, lớn nhất, ghi chú)
    ("max_absence_pct", "Tỉ lệ vắng tối đa để được dự thi (%)", 5, 50, "Vắng quá tỉ lệ này số buổi của học phần thì không được dự thi."),
    ("credits_min", "Khối lượng đăng ký tối thiểu (TC/học kỳ)", 0, 30, "Quy chế: không ít hơn 2/3 khối lượng trung bình một học kỳ."),
    ("credits_max", "Khối lượng đăng ký tối đa (TC/học kỳ)", 6, 40, "Quy chế: không vượt quá 3/2 khối lượng trung bình một học kỳ."),
    ("credits_max_warned", "Tối đa khi đang bị cảnh báo học tập (TC)", 6, 40, "Giới hạn thấp hơn cho sinh viên đang bị cảnh báo."),
    ("dismiss_after", "Số lần cảnh báo liên tiếp thì đề nghị buộc thôi học", 1, 2, "Quy chế cho phép tối đa 2 lần cảnh báo liên tiếp."),
    ("credits_per_year", "Khối lượng chuẩn một năm học (TC)", 20, 45, "Dùng xác định trình độ năm học khi xét ngưỡng điểm tích lũy."),
]


@bp.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST" and request.form.get("form") == "rules":
        vals = {}
        for key, label, lo, hi, _ in RULES:
            v = _int(request.form.get(key))
            if v is None or not lo <= v <= hi:
                flash(f"{label}: nhập số từ {lo} đến {hi}.", "error")
                return redirect(url_for("admin.settings"))
            vals[key] = v
        if vals["credits_min"] > vals["credits_max"] or vals["credits_max_warned"] > vals["credits_max"]:
            flash("Khối lượng tối thiểu và mức dành cho sinh viên bị cảnh báo không được lớn hơn mức tối đa.", "error")
            return redirect(url_for("admin.settings"))
        for k, v in vals.items():
            set_setting(k, str(v))
        audit("Cấu hình quy định đào tạo", ", ".join(f"{k}={v}" for k, v in vals.items()))
        commit()
        flash("Đã lưu quy định đào tạo.", "success")
        return redirect(url_for("admin.settings"))
    if request.method == "POST":
        mode = request.form.get("theme_mode", "auto")
        if mode != "auto" and mode not in THEMES:
            abort(400)
        set_setting("theme_mode", mode)
        set_setting("theme_effects", "1" if request.form.get("theme_effects") else "0")
        name = request.form.get("school_name", "").strip()[:120]
        if name:
            set_setting("school_name", name)
        audit("Cấu hình giao diện", mode)
        commit()
        flash("Đã lưu cấu hình giao diện.", "success")
        return redirect(url_for("admin.settings"))
    y = date.today().year
    auto = resolve_theme("auto")
    return render_template("admin/settings.html", mode=get_setting("theme_mode"), auto=auto,
                           calendar=year_calendar(y) + year_calendar(y + 1), year=y,
                           rules=[(k, label, lo, hi, note, get_setting(k)) for k, label, lo, hi, note in RULES])


@bp.route("/audit", endpoint="audit")
def audit_log():
    rows, pg = paginate("SELECT a.*, u.username, u.role FROM audit_log a LEFT JOIN users u ON u.id = a.user_id "
                        "ORDER BY a.id DESC", (), get_page(), per_page=25)
    return render_template("admin/audit.html", rows=rows, pg=pg, args={})



# ----------------------------------------------------------------------------
# HỖ TRỢ SINH VIÊN (hộp thư của bóng chat)
# ----------------------------------------------------------------------------
def _thread(thread_id):
    t = query("SELECT t.*, s.full_name, s.student_code, s.id AS sid, s.email, s.phone, s.status AS st_status, "
              "c.code AS class_code, c.major, tc.full_name AS advisor_name, tc.degree AS advisor_degree "
              "FROM support_threads t JOIN students s ON s.id = t.student_id JOIN classes c ON c.id = s.class_id "
              "LEFT JOIN teachers tc ON tc.id = c.advisor_id WHERE t.id = ?", (thread_id,), one=True)
    if t is None:
        abort(404)
    return t


@bp.route("/support")
@bp.route("/support/<int:thread_id>")
def support(thread_id=None):
    status = request.args.get("status", "open")
    q = request.args.get("q", "").strip()
    thread = msgs = ins = None
    n_alerts = 0
    if thread_id:
        thread = _thread(thread_id)
        support_mod.mark_read(thread_id, staff_messages=False)
        msgs = [support_mod.serialize(m, viewer_is_staff=True) for m in support_mod.messages(thread_id)]
        ins = student_insight(thread["sid"], with_ai=False)
        n_alerts = scalar("SELECT COUNT(*) FROM alerts WHERE student_id = ? AND status != 'resolved'", (thread["sid"],))
    threads = support_mod.thread_list(status, q)
    return render_template("admin/support.html", threads=threads, thread=thread, msgs=msgs, ins=ins,
                           n_alerts=n_alerts, status=status, q=q, canned=support_mod.CANNED,
                           office_hours=support_mod.OFFICE_HOURS)


@bp.route("/support/<int:thread_id>/messages")
def support_messages(thread_id):
    t = _thread(thread_id)
    support_mod.mark_read(thread_id, staff_messages=False)
    after = request.args.get("after", 0, type=int)
    msgs = [support_mod.serialize(m, viewer_is_staff=True) for m in support_mod.messages(thread_id, after)]
    seen = scalar("SELECT read_at IS NOT NULL FROM support_messages WHERE thread_id = ? AND from_staff = 1 "
                  "AND kind = 'text' ORDER BY id DESC LIMIT 1", (thread_id,))
    return jsonify(messages=msgs, status=t["status"], seen=bool(seen), unread=support_mod.unread_for_staff())


@bp.route("/support/<int:thread_id>/send", methods=["POST"])
def support_send(thread_id):
    _thread(thread_id)
    body, err = support_mod.check_limits(g.user["id"], request.form.get("message"))
    if err:
        return jsonify(error=err), 400
    support_mod.staff_send(thread_id, g.user, body)
    return jsonify(ok=True)


@bp.route("/support/<int:thread_id>/status", methods=["POST"])
def support_status(thread_id):
    t = _thread(thread_id)
    new = {"close": "closed", "reopen": "open"}.get(request.form.get("action"))
    if not new:
        abort(400)
    execute("UPDATE support_threads SET status = ? WHERE id = ?", (new, thread_id))
    if new == "closed":
        support_mod.add_message(thread_id, None, True, "Phòng đào tạo đã đánh dấu nội dung này là đã giải quyết. "
                                "Bạn gửi tin nhắn mới nếu cần hỗ trợ thêm.", kind="auto")
    audit("Hỗ trợ sinh viên", f"{t['student_code']}: {'đã giải quyết' if new == 'closed' else 'mở lại'}")
    commit()
    flash("Đã đánh dấu đã giải quyết." if new == "closed" else "Đã mở lại cuộc trao đổi.", "success")
    return redirect(url_for("admin.support", thread_id=thread_id, status="all" if new == "closed" else "open"))


@bp.route("/support/unread")
def support_unread():
    return jsonify(unread=support_mod.unread_for_staff())


# ----------------------------------------------------------------------------
# ĐĂNG KÝ HỌC PHẦN: đợt đăng ký, thống kê
# ----------------------------------------------------------------------------
@bp.route("/registration", methods=["GET", "POST"])
def registration():
    sems = all_semesters()
    sem_id = _int(request.values.get("semester"))
    sem = next((x for x in sems if x["id"] == sem_id), None) or reg_mod.registration_semester() or (sems[0] if sems else None)
    if request.method == "POST" and sem:
        d1, d2 = request.form.get("reg_open", ""), request.form.get("reg_close", "")
        try:
            a, b = date.fromisoformat(d1), date.fromisoformat(d2)
        except ValueError:
            flash("Ngày mở và ngày đóng không hợp lệ.", "error")
            return redirect(url_for("admin.registration", semester=sem["id"]))
        if a > b:
            flash("Ngày mở phải trước ngày đóng.", "error")
        else:
            execute("UPDATE semesters SET reg_open = ?, reg_close = ? WHERE id = ?", (a.isoformat(), b.isoformat(), sem["id"]))
            audit("Đặt đợt đăng ký học phần", f"{sem['code']}: {a:%d/%m/%Y} – {b:%d/%m/%Y}")
            commit()
            flash(f"Đã đặt đợt đăng ký {sem['code']} từ {a:%d/%m/%Y} đến {b:%d/%m/%Y}.", "success")
        return redirect(url_for("admin.registration", semester=sem["id"]))
    offers, st = [], None
    if sem:
        offers = reg_mod.offerings(sem["id"])
        st = reg_mod.stats(sem["id"])
    return render_template("admin/registration.html", sems=sems, sem=sem, offers=offers, st=st,
                           state=reg_mod.window(sem) if sem else "none")


# ----------------------------------------------------------------------------
# LỊCH THI
# ----------------------------------------------------------------------------
@bp.route("/exams", methods=["GET", "POST"])
def exams():
    sems = all_semesters()
    cur = current_semester()
    sem_id = _int(request.values.get("semester"), cur["id"])
    sem = next((x for x in sems if x["id"] == sem_id), cur)
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action in ("arrange", "rearrange"):
            n, failed = exam_mod.arrange(db, sem["id"], replace=action == "rearrange")
            audit("Xếp lịch thi tự động", f"{sem['code']}: {n} lớp")
            commit()
            flash(f"Đã xếp {n} lớp học phần." + (f" Còn {len(failed)} lớp không xếp được, cần xếp tay." if failed else ""),
                  "success" if not failed else "error")
        elif action == "edit":
            sid = _int(request.form.get("section_id"))
            slot = _int(request.form.get("slot"))
            room = (request.form.get("room") or "").strip().upper()[:20]
            d = request.form.get("exam_date", "")
            if slot is None or not 0 <= slot < len(exam_mod.EXAM_SLOTS) or not room or not sid:
                flash("Thiếu thông tin ca thi.", "error")
            else:
                s1, s2 = exam_mod.EXAM_SLOTS[slot]
                try:
                    date.fromisoformat(d)
                    msgs = exam_mod.check(db, sid, d, s1, s2, room)
                except ValueError:
                    msgs = ["Ngày thi không hợp lệ."]
                if msgs:
                    for m in msgs:
                        flash(m, "error")
                else:
                    execute("INSERT INTO exams (section_id, exam_date, start_period, end_period, room) VALUES (?,?,?,?,?) "
                            "ON CONFLICT(section_id) DO UPDATE SET exam_date = excluded.exam_date, start_period = "
                            "excluded.start_period, end_period = excluded.end_period, room = excluded.room",
                            (sid, d, s1, s2, room))
                    audit("Sửa lịch thi", f"lớp HP {sid}: {d} ca {slot + 1} phòng {room}")
                    commit()
                    flash("Đã cập nhật ca thi.", "success")
        return redirect(url_for("admin.exams", semester=sem["id"]))
    rows = exam_mod.list_exams(db, "se.semester_id = ?", (sem["id"],))
    missing = query(SECTION_SQL + " WHERE se.semester_id = ? AND se.id NOT IN (SELECT section_id FROM exams) "
                    "ORDER BY c.name", (sem["id"],))
    banned = {}
    for r in rows:
        summary, _ = att_mod.section_summary({"id": r["section_id"], "semester_id": sem["id"]})
        banned[r["section_id"]] = [eid for eid, v in summary.items() if v["banned"]]
    banned_list = []
    ids = [e for v in banned.values() for e in v]
    if ids:
        banned_list = query("SELECT e.id, s.student_code, s.full_name, c.name AS course_name, se.code AS section_code "
                            "FROM enrollments e JOIN students s ON s.id = e.student_id JOIN sections se ON se.id = e.section_id "
                            "JOIN courses c ON c.id = se.course_id WHERE e.id IN (" + ",".join("?" * len(ids)) + ") "
                            "ORDER BY c.name, s.full_name", tuple(ids))
    d1, d2 = tt_mod.exam_period(sem)
    return render_template("admin/exams.html", sems=sems, sem=sem, rows=rows, missing=missing, banned=banned,
                           banned_list=banned_list, days=exam_mod.exam_days(sem), slots=exam_mod.EXAM_SLOTS,
                           rooms=exam_mod.ROOMS, period=(d1, d2), slot_label=exam_mod.slot_label)


# ----------------------------------------------------------------------------
# PHÚC KHẢO
# ----------------------------------------------------------------------------
REGRADE_SQL = """
SELECT r.*, e.attendance, e.midterm, e.final, e.total, e.letter, s.student_code, s.full_name,
       c.name AS course_name, se.code AS section_code, sm.code AS semester, u.full_name AS handler
FROM regrade_requests r JOIN enrollments e ON e.id = r.enrollment_id JOIN students s ON s.id = e.student_id
JOIN sections se ON se.id = e.section_id JOIN courses c ON c.id = se.course_id JOIN semesters sm ON sm.id = se.semester_id
LEFT JOIN users u ON u.id = r.handled_by
"""


@bp.route("/regrades", methods=["GET", "POST"])
def regrades():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "window":
            sid = _int(request.form.get("semester_id"))
            try:
                a, b = date.fromisoformat(request.form.get("open", "")), date.fromisoformat(request.form.get("close", ""))
            except ValueError:
                a = b = None
            if not sid or not a or a > b:
                flash("Chọn học kỳ và khoảng ngày hợp lệ.", "error")
            else:
                execute("UPDATE semesters SET regrade_open = NULL, regrade_close = NULL WHERE id != ?", (sid,))
                execute("UPDATE semesters SET regrade_open = ?, regrade_close = ? WHERE id = ?", (a.isoformat(), b.isoformat(), sid))
                audit("Mở đợt phúc khảo", f"{a:%d/%m/%Y} – {b:%d/%m/%Y}")
                commit()
                flash("Đã cập nhật đợt nhận đơn phúc khảo.", "success")
        elif action in ("accept", "reject"):
            r = query(REGRADE_SQL + " WHERE r.id = ?", (_int(request.form.get("id")),), one=True)
            if r is None:
                abort(404)
            if r["status"] != "pending":
                flash("Đơn này đã được xử lý.", "error")
                return redirect(url_for("admin.regrades"))
            response = (request.form.get("response") or "").strip()[:600]
            new_final = r["final"]
            if action == "accept":
                errs = []
                new_final = parse_score(request.form.get("new_final"), "Điểm sau phúc khảo", errs)
                if errs or new_final is None:
                    flash(errs[0] if errs else "Nhập điểm cuối kỳ sau phúc khảo.", "error")
                    return redirect(url_for("admin.regrades"))
                total, letter, gpa4 = apply_grade(r["attendance"], r["midterm"], new_final)
                execute("UPDATE enrollments SET final = ?, total = ?, letter = ?, gpa4 = ?, "
                        "updated_at = datetime('now','localtime') WHERE id = ?", (new_final, total, letter, gpa4, r["enrollment_id"]))
            execute("UPDATE regrade_requests SET status = ?, new_final = ?, response = ?, handled_by = ?, "
                    "handled_at = datetime('now','localtime') WHERE id = ?",
                    ("accepted" if action == "accept" and new_final != r["final"] else "rejected", new_final, response,
                     g.user["id"], r["id"]))
            audit("Xử lý phúc khảo", f"{r['student_code']} {r['course_name']}: {r['final']} -> {new_final}")
            commit()
            flash(f"Đã xử lý đơn của {r['full_name']}." + (" Nhớ xét lại học vụ học kỳ này nếu điểm thay đổi."
                                                            if new_final != r["final"] else ""), "success")
        return redirect(url_for("admin.regrades"))
    rows = query(REGRADE_SQL + " ORDER BY r.status != 'pending', r.created_at DESC")
    open_sem = query("SELECT * FROM semesters WHERE regrade_open IS NOT NULL ORDER BY start_date DESC LIMIT 1", one=True)
    done_sems = query("SELECT * FROM semesters WHERE is_current = 0 AND start_date < date('now') ORDER BY start_date DESC")
    return render_template("admin/regrades.html", rows=rows, open_sem=open_sem, sems=done_sems)


# ----------------------------------------------------------------------------
# XÉT HỌC VỤ
# ----------------------------------------------------------------------------
@bp.route("/standings", methods=["GET", "POST"])
def standings():
    db = get_db()
    sems = [s for s in all_semesters() if not s["is_current"] and s["start_date"] < date.today().isoformat()]
    if request.method == "POST":
        sid = _int(request.form.get("semester_id"))
        ok, missing = standing_mod.gradable(db, sid) if sid else (False, 0)
        if not ok:
            flash(f"Học kỳ còn {missing} kết quả chưa có điểm tổng kết, chưa thể xét học vụ.", "error")
        else:
            counts = standing_mod.run_from(db, sid, g.user["id"])
            audit("Xét học vụ", f"học kỳ {sid}: {counts}")
            commit()
            flash(f"Đã xét học vụ: {counts['warning']} cảnh báo, {counts['dismissal']} đề nghị buộc thôi học, "
                  f"{counts['normal']} bình thường.", "success")
        return redirect(url_for("admin.standings", semester=sid))
    tab = request.args.get("tab", "result")
    sem_id = _int(request.args.get("semester")) or next(
        (s["id"] for s in sems if query("SELECT 1 FROM academic_standings WHERE semester_id = ?", (s["id"],), one=True)),
        sems[0]["id"] if sems else None)
    rows, fc, counts = [], [], {"normal": 0, "warning": 0, "dismissal": 0}
    if tab == "forecast":
        preds, _ = predictor.pending_predictions()
        fc = standing_mod.forecast(db, preds)
    elif sem_id:
        rows = standing_mod.standings(db, "a.semester_id = ?", (sem_id,))
        for r in rows:
            counts[r["result"]] += 1
    status = {s["id"]: standing_mod.gradable(db, s["id"]) for s in sems}
    done = {r[0] for r in db.execute("SELECT DISTINCT semester_id FROM academic_standings").fetchall()}
    return render_template("admin/standings.html", sems=sems, sem_id=sem_id, rows=[r for r in rows if r["result"] != "normal"],
                           counts=counts, tab=tab, fc=fc, status=status, done=done)
