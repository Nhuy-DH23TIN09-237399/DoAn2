"""
Cơ sở dữ liệu SQLite: lược đồ, kết nối theo request, hàm truy vấn, cài đặt hệ thống, nhật ký.
"""
import json
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'teacher', 'student')),
    active INTEGER NOT NULL DEFAULT 1,
    must_change INTEGER NOT NULL DEFAULT 0,
    last_login TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS teachers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    teacher_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    degree TEXT,
    department TEXT,
    email TEXT,
    phone TEXT
);

CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    major TEXT NOT NULL,
    cohort INTEGER NOT NULL,
    advisor_id INTEGER REFERENCES teachers(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    student_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    dob TEXT NOT NULL,
    gender TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    address TEXT,
    class_id INTEGER NOT NULL REFERENCES classes(id),
    status TEXT NOT NULL DEFAULT 'Đang học',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    credits INTEGER NOT NULL CHECK (credits BETWEEN 1 AND 10),
    category TEXT NOT NULL DEFAULT 'Cơ sở ngành'
);

CREATE TABLE IF NOT EXISTS semesters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    is_current INTEGER NOT NULL DEFAULT 0
);

-- Lớp học phần: một môn mở trong một học kỳ, do một giảng viên phụ trách
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    semester_id INTEGER NOT NULL REFERENCES semesters(id) ON DELETE CASCADE,
    teacher_id INTEGER REFERENCES teachers(id) ON DELETE SET NULL,
    class_id INTEGER REFERENCES classes(id) ON DELETE SET NULL,
    capacity INTEGER NOT NULL DEFAULT 60,
    grade_status TEXT NOT NULL DEFAULT 'open' CHECK (grade_status IN ('open', 'submitted', 'locked')),
    submitted_at TEXT
);

-- Sinh viên đăng ký lớp học phần + điểm (cột chưa có = NULL)
CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    attendance REAL CHECK (attendance BETWEEN 0 AND 10),
    midterm REAL CHECK (midterm BETWEEN 0 AND 10),
    final REAL CHECK (final BETWEEN 0 AND 10),
    total REAL,
    letter TEXT,
    gpa4 REAL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (section_id, student_id)
);

CREATE TABLE IF NOT EXISTS schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 2 AND 8),
    start_period INTEGER NOT NULL CHECK (start_period BETWEEN 1 AND 12),
    end_period INTEGER NOT NULL CHECK (end_period BETWEEN 1 AND 12),
    room TEXT NOT NULL,
    CHECK (end_period >= start_period)
);

-- Thay đổi theo từng buổi khi giảng viên vắng: dạy thay, hoặc nghỉ (có thể kèm dạy bù)
CREATE TABLE IF NOT EXISTS schedule_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id INTEGER NOT NULL REFERENCES schedule(id) ON DELETE CASCADE,
    original_date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('substitute', 'cancel')),
    substitute_id INTEGER REFERENCES teachers(id) ON DELETE SET NULL,
    makeup_date TEXT,
    makeup_start INTEGER CHECK (makeup_start BETWEEN 1 AND 12),
    makeup_end INTEGER CHECK (makeup_end BETWEEN 1 AND 12),
    makeup_room TEXT,
    reason TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (schedule_id, original_date),
    CHECK (kind = 'cancel' OR substitute_id IS NOT NULL),
    CHECK (makeup_date IS NULL OR makeup_end >= makeup_start)
);

CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    audience TEXT NOT NULL DEFAULT 'all',
    author_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Cảnh báo học tập: do mô hình AI đề xuất hoặc giảng viên gửi; con người xử lý
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    section_id INTEGER REFERENCES sections(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('ai', 'teacher')),
    level TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'in_progress', 'resolved')),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    handled_note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS advising_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    author_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS model_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL,
    engine TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    metrics TEXT NOT NULL,
    file TEXT,
    active INTEGER NOT NULL DEFAULT 0
);

-- Nhật ký sử dụng AI: KHÔNG lưu nội dung câu hỏi, chỉ lưu loại tính năng và kết quả
CREATE TABLE IF NOT EXISTS ai_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    role TEXT NOT NULL,
    feature TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender TEXT NOT NULL CHECK (sender IN ('user', 'assistant')),
    content TEXT NOT NULL,
    source TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Trao đổi trực tiếp sinh viên <-> Phòng đào tạo (bóng chat). Không gửi cho AI.
CREATE TABLE IF NOT EXISTS support_threads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
    topic TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    last_from_staff INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS support_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id INTEGER NOT NULL REFERENCES support_threads(id) ON DELETE CASCADE,
    sender_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    from_staff INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'text' CHECK (kind IN ('text', 'auto')),
    body TEXT NOT NULL,
    read_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Điểm danh từng buổi học
CREATE TABLE IF NOT EXISTS attendance_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
    session_date TEXT NOT NULL,
    start_period INTEGER NOT NULL,
    end_period INTEGER NOT NULL,
    taken_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    taken_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (section_id, session_date, start_period)
);

CREATE TABLE IF NOT EXISTS attendance_records (
    session_id INTEGER NOT NULL REFERENCES attendance_sessions(id) ON DELETE CASCADE,
    enrollment_id INTEGER NOT NULL REFERENCES enrollments(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('present', 'late', 'excused', 'absent')),
    PRIMARY KEY (session_id, enrollment_id)
);

-- Lịch thi kết thúc học phần (mỗi lớp học phần một ca thi)
CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL UNIQUE REFERENCES sections(id) ON DELETE CASCADE,
    exam_date TEXT NOT NULL,
    start_period INTEGER NOT NULL CHECK (start_period BETWEEN 1 AND 12),
    end_period INTEGER NOT NULL CHECK (end_period BETWEEN 1 AND 12),
    room TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Kết quả xét học vụ theo quy chế (cuối mỗi học kỳ chính)
CREATE TABLE IF NOT EXISTS academic_standings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    semester_id INTEGER NOT NULL REFERENCES semesters(id) ON DELETE CASCADE,
    sem_gpa REAL,
    cum_gpa REAL,
    credits_registered INTEGER NOT NULL DEFAULT 0,
    credits_failed INTEGER NOT NULL DEFAULT 0,
    debt_credits INTEGER NOT NULL DEFAULT 0,
    year_level INTEGER NOT NULL DEFAULT 1,
    result TEXT NOT NULL CHECK (result IN ('normal', 'warning', 'dismissal')),
    reasons TEXT NOT NULL DEFAULT '[]',
    consecutive INTEGER NOT NULL DEFAULT 0,
    decided_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    decided_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (student_id, semester_id)
);

-- Đơn phúc khảo điểm thi cuối kỳ
CREATE TABLE IF NOT EXISTS regrade_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    enrollment_id INTEGER NOT NULL UNIQUE REFERENCES enrollments(id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
    old_final REAL,
    new_final REAL,
    response TEXT,
    handled_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    handled_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX IF NOT EXISTS idx_enr_student ON enrollments(student_id);
CREATE INDEX IF NOT EXISTS idx_enr_section ON enrollments(section_id);
CREATE INDEX IF NOT EXISTS idx_sections_sem ON sections(semester_id);
CREATE INDEX IF NOT EXISTS idx_sections_teacher ON sections(teacher_id);
CREATE INDEX IF NOT EXISTS idx_schedule_section ON schedule(section_id);
CREATE INDEX IF NOT EXISTS idx_alerts_student ON alerts(student_id);
CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_messages(user_id);
CREATE INDEX IF NOT EXISTS idx_changes_date ON schedule_changes(original_date);
CREATE INDEX IF NOT EXISTS idx_support_msg ON support_messages(thread_id, id);
CREATE INDEX IF NOT EXISTS idx_att_section ON attendance_sessions(section_id);
CREATE INDEX IF NOT EXISTS idx_att_rec_enr ON attendance_records(enrollment_id);
CREATE INDEX IF NOT EXISTS idx_standing_sem ON academic_standings(semester_id);
CREATE INDEX IF NOT EXISTS idx_support_unread ON support_messages(from_staff, read_at);
CREATE INDEX IF NOT EXISTS idx_changes_makeup ON schedule_changes(makeup_date);
CREATE INDEX IF NOT EXISTS idx_ailogs_time ON ai_logs(created_at);
"""

DEFAULT_SETTINGS = {
    "theme_mode": "auto",        # auto | default | <khóa theme>
    "theme_effects": "1",        # hiệu ứng rơi (tuyết, cánh hoa...)
    "llm_enabled": "1",          # cho phép gọi Claude nếu có API key
    "chat_daily_limit": "40",    # số câu hỏi / người / ngày
    "school_name": "Trường Đại học Công nghệ Phương Nam",
    "max_absence_pct": "20",     # vắng quá tỉ lệ này số buổi của học phần thì không được dự thi
    "credits_min": "10",         # khối lượng đăng ký tối thiểu / học kỳ
    "credits_max": "25",         # tối đa
    "credits_max_warned": "14",  # tối đa với sinh viên đang bị cảnh báo học tập
    "dismiss_after": "2",        # số lần cảnh báo liên tiếp thì đề nghị buộc thôi học (quy chế: không quá 2)
    "credits_per_year": "30",    # khối lượng chuẩn một năm (M), dùng xác định trình độ năm học
}

# Cột thêm sau phiên bản đầu: tự bổ sung vào CSDL cũ khi khởi động
MIGRATIONS = {
    "semesters": [("reg_open", "TEXT"), ("reg_close", "TEXT"), ("regrade_open", "TEXT"), ("regrade_close", "TEXT")],
}


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, params=(), one=False):
    rows = get_db().execute(sql, params).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def scalar(sql, params=()):
    row = get_db().execute(sql, params).fetchone()
    return row[0] if row else None


def execute(sql, params=()):
    db = get_db()
    cur = db.execute(sql, params)
    return cur.lastrowid


def commit():
    get_db().commit()


def migrate(conn):
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, typ in cols:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")


def init_schema(conn):
    conn.executescript(SCHEMA)
    migrate(conn)
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
    conn.commit()


# ----------------------------------------------------------------------------
# CÀI ĐẶT & NHẬT KÝ
# ----------------------------------------------------------------------------
def int_setting(key):
    try:
        return int(get_setting(key))
    except (TypeError, ValueError):
        return int(DEFAULT_SETTINGS[key])


def get_setting(key, default=None):
    if "settings_cache" not in g:
        g.settings_cache = {r["key"]: r["value"] for r in query("SELECT key, value FROM settings")}
    return g.settings_cache.get(key, DEFAULT_SETTINGS.get(key, default))


def set_setting(key, value):
    execute("INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))
    g.pop("settings_cache", None)


def audit(action, detail=""):
    uid = g.user["id"] if g.get("user") else None
    if isinstance(detail, (dict, list)):
        detail = json.dumps(detail, ensure_ascii=False)
    execute("INSERT INTO audit_log (user_id, action, detail) VALUES (?, ?, ?)",
            (uid, action, detail))
