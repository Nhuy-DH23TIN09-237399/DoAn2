"""
HỆ THỐNG QUẢN LÝ SINH VIÊN VÀ DỰ ĐOÁN KẾT QUẢ HỌC TẬP BẰNG AI
Flask + SQLite + scikit-learn (+ Claude tùy chọn)

Chạy:   pip install -r requirements.txt
        python app.py            ->  http://127.0.0.1:5000

Tài khoản mẫu (mật khẩu):
  admin            admin123     Phòng đào tạo
  gv01 ... gv10    gv123456     Giảng viên (gv01 cố vấn lớp DH..CNTT khóa trước)
  sv240001         sv123456     Sinh viên học tốt
  sv240005         sv123456     Sinh viên có nguy cơ (để xem cảnh báo)

Biến môi trường (tùy chọn):
  SECRET_KEY          khóa ký phiên đăng nhập
  ANTHROPIC_API_KEY   bật Claude để giải thích dự đoán và chat (không có vẫn chạy đầy đủ)
                      có thể ghi vào file .env cạnh app.py thay vì đặt biến môi trường
  ANTHROPIC_MODEL     đổi model Claude (mặc định claude-sonnet-5-5)
  QLSV_DB             đường dẫn file CSDL
"""
import logging
import os
import secrets
from datetime import date, datetime

from flask import Flask, g, render_template, request

from core import db as dbm
from core.academics import ALERT_STATUS, GRADE_STATUS, PERIOD_STARTS, WEEKDAYS
from core.grading import PASS_SCORE, classify
from core.security import ROLE_LABEL, check_csrf, csrf_token, guard_request, load_user
from core.themes import THEMES, days_text, resolve_theme, upcoming_holiday

NAV = {
    # chuỗi = tiêu đề nhóm; bộ 4 = (endpoint, nhãn, biểu tượng, tiền tố endpoint để đánh dấu đang chọn)
    "admin": [
        ("admin.dashboard", "Tổng quan", "home", "admin.dashboard"),
        ("admin.alerts", "Cảnh báo học tập", "alert", "admin.alert"),
        ("admin.support", "Hỗ trợ sinh viên", "chat", "admin.support"),
        "Hồ sơ & danh mục",
        ("admin.students", "Sinh viên", "users", "admin.student"),
        ("admin.teachers", "Giảng viên", "user", "admin.teacher"),
        ("admin.classes", "Lớp sinh hoạt", "layers", "admin.class"),
        ("admin.courses", "Môn học", "book", "admin.course"),
        "Tổ chức đào tạo",
        ("admin.registration", "Đăng ký học phần", "plus", "admin.registration"),
        ("admin.sections", "Lớp học phần", "grid", "admin.section"),
        ("admin.schedule", "Thời khóa biểu", "calendar", "admin.schedule"),
        ("admin.exams", "Lịch thi", "clock", "admin.exam"),
        ("admin.regrades", "Phúc khảo", "flag", "admin.regrade"),
        ("admin.standings", "Xét học vụ", "shield", "admin.standing"),
        "Hệ thống",
        ("admin.ai_model", "Mô hình AI", "spark", "admin.ai"),
        ("admin.announcements", "Thông báo", "bell", "admin.announcement"),
        ("admin.accounts", "Tài khoản", "key", "admin.account"),
        ("admin.settings", "Cấu hình", "palette", "admin.setting"),
        ("admin.audit", "Nhật ký", "list", "admin.audit"),
    ],
    "teacher": [
        ("teacher.dashboard", "Tổng quan", "home", "teacher.dashboard"),
        ("teacher.sections", "Lớp học phần", "grid", "teacher.section"),
        ("teacher.attendance_today", "Điểm danh", "check", "teacher.attendance"),
        ("teacher.advising", "Cố vấn học tập", "users", "teacher.advis"),
        ("teacher.schedule", "Lịch giảng dạy", "calendar", "teacher.schedule"),
        ("teacher.exams", "Lịch thi", "clock", "teacher.exam"),
        ("teacher.assistant", "Trợ lý AI", "spark", "teacher.assistant"),
        ("teacher.announcements", "Thông báo", "bell", "teacher.announcement"),
    ],
    "student": [
        ("student.dashboard", "Tổng quan", "home", "student.dashboard"),
        ("student.predictions", "Dự báo học tập", "spark", "student.prediction"),
        ("student.results", "Kết quả học tập", "book", "student.result"),
        "Học vụ",
        ("student.registration", "Đăng ký học phần", "plus", "student.registration"),
        ("student.schedule", "Lịch học", "calendar", "student.schedule"),
        ("student.attendance", "Chuyên cần", "check", "student.attendance"),
        ("student.exams", "Lịch thi", "clock", "student.exam"),
        ("student.regrades", "Phúc khảo", "flag", "student.regrade"),
        "Hỗ trợ",
        ("student.assistant", "Trợ lý học tập", "chat", "student.assistant"),
        ("common.notifications", "Thông báo", "bell", "common.notification"),
    ],
}


def _secret_key(instance_path):
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = os.path.join(instance_path, ".secret_key")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def load_dotenv(path):
    """Đọc file .env (KEY=VALUE mỗi dòng). Biến đã đặt sẵn trong hệ thống được ưu tiên giữ nguyên."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip().removeprefix("export ").strip()
            value = value.strip().strip('"').strip("'")
            if key and value and not os.environ.get(key):
                os.environ[key] = value


def create_app(test_config=None):
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)
    app.config.update(
        DATABASE=os.environ.get("QLSV_DB", os.path.join(app.instance_path, "qlsv_ai.db")),
        MODEL_DIR=os.path.join(app.instance_path, "models"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        SEED_DEMO=True,
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _secret_key(app.instance_path)

    app.teardown_appcontext(dbm.close_db)
    app.before_request(check_csrf)
    app.before_request(load_user)
    app.before_request(guard_request)

    from views import admin, auth, common, student, teacher
    for bp in (auth.bp, common.bp, admin.bp, teacher.bp, student.bp):
        app.register_blueprint(bp)

    app.jinja_env.globals.update(nice_step=_nice_step, csrf_token=csrf_token, WEEKDAYS=WEEKDAYS, PERIOD_STARTS=PERIOD_STARTS,
                                 PASS_SCORE=PASS_SCORE, classify=classify, ROLE_LABEL=ROLE_LABEL,
                                 GRADE_STATUS=GRADE_STATUS, ALERT_STATUS=ALERT_STATUS, THEMES=THEMES)

    @app.context_processor
    def inject():
        u = g.get("user")
        preview = request.args.get("theme_preview")
        theme = resolve_theme(dbm.get_setting("theme_mode") or "auto", preview=preview)
        up = upcoming_holiday()
        ctx = {"me": u, "role": u["role"] if u else None, "theme": theme,
               "effects_on": dbm.get_setting("theme_effects") == "1",
               "upcoming": dict(up, when=days_text(up["days"])) if up else None,
               "school_name": dbm.get_setting("school_name"),
               "nav": NAV.get(u["role"], []) if u else [], "today": date.today()}
        if u:
            ctx["notif_count"] = _notif_count(u)
            from core import support as support_mod
            ctx.update(office_open=support_mod.is_office_hours(), office_hours=support_mod.OFFICE_HOURS,
                       support_topics=support_mod.TOPICS)
            if u["role"] == "student" and g.get("student"):
                ctx["support_unread"] = support_mod.unread_for_student(g.student["id"])
            elif u["role"] == "admin":
                ctx["support_unread"] = support_mod.unread_for_staff()
            ctx["nav_counts"] = {"admin.alerts": ctx["notif_count"] if u["role"] == "admin" else 0,
                                 "admin.support": ctx.get("support_unread", 0) if u["role"] == "admin" else 0}
        return ctx

    @app.template_filter("score")
    def fmt_score(v):
        return "—" if v is None else f"{v:.1f}"

    @app.template_filter("gpa")
    def fmt_gpa(v):
        return "—" if v is None else f"{v:.2f}"

    @app.template_filter("pct")
    def fmt_pct(v):
        return "—" if v is None else f"{round(v * 100)}%"

    @app.template_filter("dmy")
    def fmt_dmy(v):
        if not v:
            return ""
        if isinstance(v, date):
            return v.strftime("%d/%m/%Y")
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                d = datetime.strptime(v, fmt)
                return d.strftime("%d/%m/%Y %H:%M" if " " in fmt else "%d/%m/%Y")
            except ValueError:
                continue
        return v

    @app.template_filter("zip")
    def fmt_zip(a, b):
        return list(zip(a, b))

    @app.template_filter("blank")
    def fmt_blank(v):
        return "" if v is None else v

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; script-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; connect-src 'self'; frame-ancestors 'none'")
        return resp

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def handle_error(err):
        titles = {400: "Yêu cầu không hợp lệ", 401: "Cần đăng nhập", 403: "Không có quyền truy cập",
                  404: "Không tìm thấy", 413: "Tệp quá lớn", 429: "Thao tác quá nhanh"}
        default = {403: "Tài khoản của bạn không có quyền thực hiện thao tác này.",
                   404: "Trang hoặc dữ liệu bạn tìm không tồn tại hoặc đã bị xóa.",
                   413: "Tệp tải lên vượt quá 2 MB."}
        msg = err.description if err.code in (400, 429) or (err.description and "Tài khoản" in str(err.description)) \
            else default.get(err.code, err.description)
        return render_template("shared/error.html", code=err.code, title=titles.get(err.code, "Lỗi"),
                               message=msg), err.code

    init_db(app)

    @app.cli.command("init-db")
    def init_db_cmd():
        """Tạo CSDL, dữ liệu mẫu và huấn luyện mô hình: flask --app app init-db"""
        init_db(app)
        print("Đã khởi tạo CSDL và mô hình.")

    @app.cli.command("train")
    def train_cmd():
        """Huấn luyện lại mô hình dự đoán: flask --app app train"""
        from ai import predictor
        with app.app_context():
            v, m = predictor.train(dbm.get_db(), app.config["MODEL_DIR"])
            print(f"Mô hình v{v}: MAE={m['mae']} (mốc so sánh {m['baseline_mae']}), AUC={m['auc']}")

    return app


def _nice_step(raw):
    """Bước chia trục "đẹp" (1, 2, 5 x 10^k) cho biểu đồ cột."""
    import math
    if raw <= 0:
        return 1
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if m * mag >= raw:
            return int(m * mag) if m * mag >= 1 else m * mag
    return int(10 * mag)


def _notif_count(u):
    from core.db import scalar
    if u["role"] == "student" and g.get("student"):
        return scalar("SELECT COUNT(*) FROM alerts WHERE student_id = ? AND status != 'resolved'",
                      (g.student["id"],)) or 0
    if u["role"] == "admin":
        return scalar("SELECT COUNT(*) FROM alerts WHERE status = 'new'") or 0
    if u["role"] == "teacher" and g.get("teacher"):
        return scalar("SELECT COUNT(*) FROM alerts a JOIN students s ON s.id = a.student_id "
                      "JOIN classes c ON c.id = s.class_id WHERE a.status = 'new' AND c.advisor_id = ?",
                      (g.teacher["id"],)) or 0
    return 0


def init_db(app):
    """Tạo lược đồ; lần đầu thì nạp dữ liệu mẫu, huấn luyện mô hình và quét cảnh báo."""
    conn = dbm.connect(app.config["DATABASE"])
    try:
        dbm.init_schema(conn)
        fresh = not conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if fresh and app.config.get("SEED_DEMO"):
            from core.seed import seed_demo
            seed_demo(conn)
    finally:
        conn.close()
    with app.app_context():
        from ai import predictor
        result = predictor.ensure_model(dbm.get_db(), app.config["MODEL_DIR"])
        if result and fresh:
            g.user = None
            predictor.scan_alerts()
        dbm.close_db()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app = create_app()
    # debug=False mặc định để an toàn; bật bằng: FLASK_DEBUG=1 python app.py
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
