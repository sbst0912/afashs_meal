import os
import sqlite3

DB_PATH = os.environ.get("DB_PATH", "school.db")

db = sqlite3.connect(DB_PATH)
cur = db.cursor()

# 전부 초기화
cur.execute("DROP TABLE IF EXISTS users")
cur.execute("DROP TABLE IF EXISTS week_settings")
cur.execute("DROP TABLE IF EXISTS meal_slots")
cur.execute("DROP TABLE IF EXISTS meal_requests")
cur.execute("DROP TABLE IF EXISTS sleepout_slots")
cur.execute("DROP TABLE IF EXISTS sleepout_requests")
cur.execute("DROP TABLE IF EXISTS week_restrictions")

# 사용자
cur.execute("""
CREATE TABLE users (
    student_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    password TEXT NOT NULL,
    is_admin INTEGER NOT NULL,
    restricted INTEGER NOT NULL DEFAULT 0
)
""")

# ✅ 주차별 기간 설정 (식수/외박 분리 + 교환 종료)
cur.execute("""
CREATE TABLE week_settings (
    month INTEGER NOT NULL,
    week INTEGER NOT NULL,

    meal_apply_start TEXT NOT NULL,      -- "YYYY-MM-DD HH:MM"
    meal_apply_end   TEXT NOT NULL,      -- "YYYY-MM-DD HH:MM"

    sleep_apply_start TEXT NOT NULL,     -- "YYYY-MM-DD HH:MM"
    sleep_apply_end   TEXT NOT NULL,     -- "YYYY-MM-DD HH:MM"

    exchange_end      TEXT NOT NULL,     -- "YYYY-MM-DD HH:MM"

    PRIMARY KEY (month, week)
)
""")

# ✅ 관리자 식수 슬롯(날짜+요일+타입)
cur.execute("""
CREATE TABLE meal_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month INTEGER NOT NULL,
    week INTEGER NOT NULL,
    slot_date TEXT NOT NULL,     -- "YYYY-MM-DD"
    weekday TEXT NOT NULL,       -- "월/화/수/목/금/토/일"
    meal_type TEXT NOT NULL      -- "조/중/석/브"
)
""")

# ✅ 학생 식수 신청(슬롯 단위)
cur.execute("""
CREATE TABLE meal_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL,
    slot_id INTEGER NOT NULL,
    UNIQUE(student_id, slot_id),
    FOREIGN KEY(student_id) REFERENCES users(student_id),
    FOREIGN KEY(slot_id) REFERENCES meal_slots(id)
)
""")

# ✅ 관리자 외박 슬롯(날짜+요일)
cur.execute("""
CREATE TABLE sleepout_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month INTEGER NOT NULL,
    week INTEGER NOT NULL,
    slot_date TEXT NOT NULL,     -- "YYYY-MM-DD"
    weekday TEXT NOT NULL        -- "월/화/수/목/금/토/일"
)
""")

# ✅ 학생 외박 신청(슬롯 단위)
cur.execute("""
CREATE TABLE sleepout_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL,
    slot_id INTEGER NOT NULL,
    UNIQUE(student_id, slot_id),
    FOREIGN KEY(student_id) REFERENCES users(student_id),
    FOREIGN KEY(slot_id) REFERENCES sleepout_slots(id)
)
""")

# ✅ 주차별 외출제한(주차 단위로 제한)
cur.execute("""
CREATE TABLE week_restrictions (
    month INTEGER NOT NULL,
    week INTEGER NOT NULL,
    student_id TEXT NOT NULL,
    restricted INTEGER NOT NULL, -- 0/1
    PRIMARY KEY (month, week, student_id),
    FOREIGN KEY(student_id) REFERENCES users(student_id)
)
""")

# 관리자 계정
cur.execute("""
INSERT INTO users (student_id, name, password, is_admin, restricted)
VALUES ('0000', '관리자', '1234', 1, 0)
""")

db.commit()
db.close()

print("✅ DB 초기화 완료 (관리자: 0000 / 1234)")