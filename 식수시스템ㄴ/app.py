import os
import sqlite3
from datetime import date, timedelta, datetime

from flask import Flask, render_template, request, redirect, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "school_secret")

DB_PATH = os.environ.get("DB_PATH", "school.db")


def get_db():
    return sqlite3.connect(DB_PATH)


def now_local():
    return datetime.now()


def weekday_kr_from_date(date_str: str) -> str:
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    mapping = ["월", "화", "수", "목", "금", "토", "일"]
    return mapping[d.weekday()]


def meal_order(meal_type: str) -> int:
    order = {"조": 1, "중": 2, "브": 3, "석": 4}
    return order.get(meal_type, 99)


def force_apply_all_meals_for_week(db, month: int, week: int, student_id: str):
    cur = db.cursor()
    cur.execute("SELECT id FROM meal_slots WHERE month=? AND week=?", (month, week))
    slot_ids = [r[0] for r in cur.fetchall()]
    if not slot_ids:
        return
    for slot_id in slot_ids:
        cur.execute(
            "INSERT OR IGNORE INTO meal_requests (student_id, slot_id) VALUES (?, ?)",
            (student_id, slot_id)
        )


def get_week_setting(db, month: int, week: int):
    cur = db.cursor()
    cur.execute("""
        SELECT meal_apply_start, meal_apply_end,
               sleep_apply_start, sleep_apply_end,
               exchange_end
        FROM week_settings
        WHERE month=? AND week=?
    """, (month, week))
    row = cur.fetchone()
    if not row:
        return None
    return {
        "meal_apply_start": datetime.strptime(row[0], "%Y-%m-%d %H:%M"),
        "meal_apply_end": datetime.strptime(row[1], "%Y-%m-%d %H:%M"),
        "sleep_apply_start": datetime.strptime(row[2], "%Y-%m-%d %H:%M"),
        "sleep_apply_end": datetime.strptime(row[3], "%Y-%m-%d %H:%M"),
        "exchange_end": datetime.strptime(row[4], "%Y-%m-%d %H:%M"),
    }


def is_week_restricted(db, month: int, week: int, student_id: str) -> bool:
    cur = db.cursor()
    cur.execute("""
        SELECT restricted
        FROM week_restrictions
        WHERE month=? AND week=? AND student_id=?
    """, (month, week, student_id))
    row = cur.fetchone()
    return bool(row and int(row[0]) == 1)


def fetch_meal_slots(db, month: int, week: int):
    cur = db.cursor()
    cur.execute("""
        SELECT id, slot_date, weekday, meal_type
        FROM meal_slots
        WHERE month=? AND week=?
    """, (month, week))
    rows = cur.fetchall()

    slots = []
    for slot_id, slot_date, weekday, meal_type_ in rows:
        slots.append({
            "id": slot_id,
            "slot_date": slot_date,
            "weekday": weekday,
            "meal_type": meal_type_,
            "label": f"{weekday}{meal_type_}",
            "order_key": (slot_date, meal_order(meal_type_))
        })
    slots.sort(key=lambda x: x["order_key"])
    return slots


def fetch_sleep_slots(db, month: int, week: int):
    cur = db.cursor()
    cur.execute("""
        SELECT id, slot_date, weekday
        FROM sleepout_slots
        WHERE month=? AND week=?
    """, (month, week))
    rows = cur.fetchall()

    slots = []
    for slot_id, slot_date, weekday in rows:
        slots.append({
            "id": slot_id,
            "slot_date": slot_date,
            "weekday": weekday,
            "order_key": slot_date
        })
    slots.sort(key=lambda x: x["order_key"])
    return slots


def fetch_applied_meal_ids(db, student_id: str, month: int, week: int):
    cur = db.cursor()
    cur.execute("""
        SELECT mr.slot_id
        FROM meal_requests mr
        JOIN meal_slots ms ON ms.id = mr.slot_id
        WHERE mr.student_id=? AND ms.month=? AND ms.week=?
    """, (student_id, month, week))
    return set([r[0] for r in cur.fetchall()])


def fetch_applied_sleep_ids(db, student_id: str, month: int, week: int):
    cur = db.cursor()
    cur.execute("""
        SELECT sr.slot_id
        FROM sleepout_requests sr
        JOIN sleepout_slots ss ON ss.id = sr.slot_id
        WHERE sr.student_id=? AND ss.month=? AND ss.week=?
    """, (student_id, month, week))
    return set([r[0] for r in cur.fetchall()])


# =====================
# 로그인
# =====================
@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        sid = request.form["student_id"].strip()
        pw = request.form["password"].strip()

        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT student_id, is_admin FROM users WHERE student_id=? AND password=?", (sid, pw))
        user = cur.fetchone()
        db.close()

        if user:
            session["user"] = user[0]
            session["admin"] = int(user[1])
            return redirect("/dashboard")

        return "로그인 실패 (교번/비밀번호 확인)"

    return render_template("login.html")


# =====================
# 학생 비밀번호 변경
# =====================
@app.route("/password", methods=["GET", "POST"])
def change_password():
    if "user" not in session:
        return redirect("/")

    sid = session["user"]

    if request.method == "POST":
        current_pw = request.form["current_password"].strip()
        new_pw = request.form["new_password"].strip()
        new_pw2 = request.form["new_password2"].strip()

        if new_pw != new_pw2:
            return "새 비밀번호가 서로 달라요."
        if len(new_pw) < 4:
            return "비밀번호는 4자리 이상으로 해줘."

        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT password FROM users WHERE student_id=?", (sid,))
        row = cur.fetchone()
        if not row:
            db.close()
            return "사용자 정보가 없습니다."

        if row[0] != current_pw:
            db.close()
            return "현재 비밀번호가 틀렸습니다."

        cur.execute("UPDATE users SET password=? WHERE student_id=?", (new_pw, sid))
        db.commit()
        db.close()
        return redirect("/dashboard")

    return render_template("change_password.html")


# =====================
# 대시보드
# =====================
@app.route("/dashboard")
def dashboard():
    if "user" not in session:
        return redirect("/")

    today = date.today()
    friday = today + timedelta((4 - today.weekday()) % 7)
    sunday = friday + timedelta(days=2)

    sid = session["user"]

    sel_month = request.args.get("month", type=int) or friday.month
    sel_week = request.args.get("week", type=int) or ((friday.day - 1) // 7 + 1)

    db = get_db()
    setting = get_week_setting(db, sel_month, sel_week)

    meal_slots = fetch_meal_slots(db, sel_month, sel_week)
    sleep_slots = fetch_sleep_slots(db, sel_month, sel_week)

    applied_meal_ids = fetch_applied_meal_ids(db, sid, sel_month, sel_week)
    applied_sleep_ids = fetch_applied_sleep_ids(db, sid, sel_month, sel_week)

    week_restricted = is_week_restricted(db, sel_month, sel_week, sid)

    # ✅ 외출제한이면: 식수 전부 강제 신청
    if week_restricted:
        force_apply_all_meals_for_week(db, sel_month, sel_week, sid)
        db.commit()
        applied_meal_ids = fetch_applied_meal_ids(db, sid, sel_month, sel_week)

    db.close()

    now = now_local()

    meal_period_text = "관리자가 아직 식수 신청기간을 설정하지 않았어요."
    sleep_period_text = "관리자가 아직 외박 신청기간을 설정하지 않았어요."
    exchange_text = "관리자가 아직 교환 종료시간을 설정하지 않았어요."

    can_meal_apply = False
    can_sleep_apply = False
    can_exchange = False

    if setting:
        ms = setting["meal_apply_start"]
        me = setting["meal_apply_end"]
        ss = setting["sleep_apply_start"]
        se = setting["sleep_apply_end"]
        ex_end = setting["exchange_end"]

        meal_period_text = f"{ms:%Y-%m-%d %H:%M} ~ {me:%Y-%m-%d %H:%M}"
        sleep_period_text = f"{ss:%Y-%m-%d %H:%M} ~ {se:%Y-%m-%d %H:%M}"
        exchange_text = f"{me:%Y-%m-%d %H:%M} 이후 ~ {ex_end:%Y-%m-%d %H:%M}"

        can_meal_apply = (ms <= now <= me)
        can_sleep_apply = (ss <= now <= se)
        can_exchange = (now > me) and (now <= ex_end)

    # ✅ 외출제한이면: 외박 신청/교환 불가
    if week_restricted:
        can_sleep_apply = False
        can_exchange = False

    return render_template(
        "dashboard.html",
        generation=57,

        sel_month=sel_month,
        sel_week=sel_week,

        week_restricted=week_restricted,

        meal_period_text=meal_period_text,
        sleep_period_text=sleep_period_text,
        exchange_text=exchange_text,

        can_meal_apply=can_meal_apply,
        can_sleep_apply=can_sleep_apply,
        can_exchange=can_exchange,

        meal_slots=meal_slots,
        sleep_slots=sleep_slots,

        applied_meal_ids=applied_meal_ids,
        applied_sleep_ids=applied_sleep_ids
    )


# =====================
# 식수 신청/취소
# =====================
@app.route("/apply_meals", methods=["POST"])
def apply_meals():
    if "user" not in session:
        return redirect("/")

    sid = session["user"]
    month = int(request.form["month"])
    week = int(request.form["week"])
    checked_ids = set([int(x) for x in request.form.getlist("meal_slot_id")])

    db = get_db()

    # ✅ 외출제한 주차면 무조건 전부 신청으로 고정
    if is_week_restricted(db, month, week, sid):
        force_apply_all_meals_for_week(db, month, week, sid)
        db.commit()
        db.close()
        return redirect(f"/dashboard?month={month}&week={week}")

    setting = get_week_setting(db, month, week)
    if not setting:
        db.close()
        return "관리자가 식수 신청기간을 아직 설정하지 않았습니다."

    now = now_local()
    if not (setting["meal_apply_start"] <= now <= setting["meal_apply_end"]):
        db.close()
        return "식수 신청기간이 아닙니다. (신청/취소 불가)"

    cur = db.cursor()
    cur.execute("""
        DELETE FROM meal_requests
        WHERE student_id=?
          AND slot_id IN (SELECT id FROM meal_slots WHERE month=? AND week=?)
    """, (sid, month, week))

    for slot_id in checked_ids:
        cur.execute("INSERT OR IGNORE INTO meal_requests (student_id, slot_id) VALUES (?, ?)", (sid, slot_id))

    db.commit()
    db.close()
    return redirect(f"/dashboard?month={month}&week={week}")


# =====================
# 외박 신청/취소
# =====================
@app.route("/apply_sleepouts", methods=["POST"])
def apply_sleepouts():
    if "user" not in session:
        return redirect("/")

    sid = session["user"]
    month = int(request.form["month"])
    week = int(request.form["week"])
    checked_ids = set([int(x) for x in request.form.getlist("sleep_slot_id")])

    db = get_db()
    setting = get_week_setting(db, month, week)
    if not setting:
        db.close()
        return "관리자가 외박 신청기간을 아직 설정하지 않았습니다."

    if is_week_restricted(db, month, week, sid):
        db.close()
        return "외출제한 주차라 외박 신청 불가"

    now = now_local()
    if not (setting["sleep_apply_start"] <= now <= setting["sleep_apply_end"]):
        db.close()
        return "외박 신청기간이 아닙니다. (신청/취소 불가)"

    cur = db.cursor()
    cur.execute("""
        DELETE FROM sleepout_requests
        WHERE student_id=?
          AND slot_id IN (SELECT id FROM sleepout_slots WHERE month=? AND week=?)
    """, (sid, month, week))

    for slot_id in checked_ids:
        cur.execute("INSERT OR IGNORE INTO sleepout_requests (student_id, slot_id) VALUES (?, ?)", (sid, slot_id))

    db.commit()
    db.close()
    return redirect(f"/dashboard?month={month}&week={week}")


# =====================
# 식수 교환 (외박은 교환X)
# =====================
@app.route("/exchange", methods=["POST"])
def exchange():
    if "user" not in session:
        return redirect("/")

    my_id = session["user"]
    target_id = request.form["target_id"].strip()
    month = int(request.form["month"])
    week = int(request.form["week"])
    slot_id = int(request.form["meal_slot_id"])

    if target_id == my_id:
        return "자기 자신과는 교환할 수 없음"

    db = get_db()
    setting = get_week_setting(db, month, week)
    if not setting:
        db.close()
        return "관리자가 기간을 아직 설정하지 않았습니다."

    if is_week_restricted(db, month, week, my_id):
        db.close()
        return "외출제한 주차라 교환 불가"
    if is_week_restricted(db, month, week, target_id):
        db.close()
        return "상대가 외출제한 주차라 교환 불가"

    cur = db.cursor()
    cur.execute("SELECT 1 FROM users WHERE student_id=?", (target_id,))
    if not cur.fetchone():
        db.close()
        return "상대 교번이 존재하지 않음"

    now = now_local()
    if now <= setting["meal_apply_end"]:
        db.close()
        return "아직 식수 신청기간입니다. (교환 불가)"
    if now > setting["exchange_end"]:
        db.close()
        return "교환 기간이 끝났습니다. (교환 불가)"

    cur.execute("SELECT 1 FROM meal_slots WHERE id=? AND month=? AND week=?", (slot_id, month, week))
    if not cur.fetchone():
        db.close()
        return "잘못된 교환 대상(식수 슬롯)입니다."

    cur.execute("SELECT 1 FROM meal_requests WHERE student_id=? AND slot_id=?", (my_id, slot_id))
    my_has = cur.fetchone() is not None
    cur.execute("SELECT 1 FROM meal_requests WHERE student_id=? AND slot_id=?", (target_id, slot_id))
    target_has = cur.fetchone() is not None

    if my_has == target_has:
        db.close()
        return "교환 불가 (둘 다 신청/둘 다 미신청)"

    if my_has:
        cur.execute("DELETE FROM meal_requests WHERE student_id=? AND slot_id=?", (my_id, slot_id))
        cur.execute("INSERT OR IGNORE INTO meal_requests (student_id, slot_id) VALUES (?, ?)", (target_id, slot_id))
    else:
        cur.execute("DELETE FROM meal_requests WHERE student_id=? AND slot_id=?", (target_id, slot_id))
        cur.execute("INSERT OR IGNORE INTO meal_requests (student_id, slot_id) VALUES (?, ?)", (my_id, slot_id))

    db.commit()
    db.close()
    return "✅ 교환 완료"


# =====================
# 관리자
# =====================
@app.route("/admin")
def admin():
    if session.get("admin") != 1:
        return "관리자만 접근 가능"
    return render_template("admin.html")


@app.route("/admin/users")
def admin_users():
    if session.get("admin") != 1:
        return "관리자만 접근 가능"

    q = request.args.get("q", "").strip()

    db = get_db()
    cur = db.cursor()

    if q:
        cur.execute("""
            SELECT student_id, name, is_admin
            FROM users
            WHERE student_id LIKE ? OR name LIKE ?
            ORDER BY student_id
        """, (f"%{q}%", f"%{q}%"))
    else:
        cur.execute("""
            SELECT student_id, name, is_admin
            FROM users
            ORDER BY student_id
        """)

    users = cur.fetchall()
    db.close()

    return render_template("admin_users.html", users=users, q=q)


@app.route("/admin/users/add", methods=["POST"])
def admin_users_add():
    if session.get("admin") != 1:
        return "권한 없음"

    sid = request.form["student_id"].strip()
    name = request.form["name"].strip()
    is_admin = 1 if request.form.get("admin") else 0
    initial_pw = request.form.get("password", "").strip() or "0000"

    db = get_db()
    cur = db.cursor()

    cur.execute("SELECT 1 FROM users WHERE student_id=?", (sid,))
    if cur.fetchone():
        db.close()
        return "이미 존재하는 교번입니다."

    cur.execute("""
        INSERT INTO users (student_id, name, password, is_admin, restricted)
        VALUES (?, ?, ?, ?, 0)
    """, (sid, name, initial_pw, is_admin))

    db.commit()
    db.close()
    return redirect("/admin/users")


@app.route("/admin/users/delete", methods=["POST"])
def admin_users_delete():
    if session.get("admin") != 1:
        return "권한 없음"

    sid = request.form["student_id"].strip()
    if sid == "0000":
        return "관리자(0000)는 삭제할 수 없습니다."

    db = get_db()
    cur = db.cursor()

    cur.execute("DELETE FROM meal_requests WHERE student_id=?", (sid,))
    cur.execute("DELETE FROM sleepout_requests WHERE student_id=?", (sid,))
    cur.execute("DELETE FROM week_restrictions WHERE student_id=?", (sid,))
    cur.execute("DELETE FROM users WHERE student_id=?", (sid,))

    db.commit()
    db.close()
    return redirect("/admin/users")


@app.route("/admin/users/reset_pw", methods=["POST"])
def admin_users_reset_pw():
    if session.get("admin") != 1:
        return "권한 없음"

    sid = request.form["student_id"].strip()

    db = get_db()
    cur = db.cursor()
    cur.execute("UPDATE users SET password=? WHERE student_id=?", ("0000", sid))
    db.commit()
    db.close()
    return redirect("/admin/users")


@app.route("/admin/periods", methods=["GET", "POST"])
def admin_periods():
    if session.get("admin") != 1:
        return "관리자만 접근 가능"

    db = get_db()
    cur = db.cursor()

    if request.method == "POST":
        month = int(request.form["month"])
        week = int(request.form["week"])

        meal_apply_start = request.form["meal_apply_start"]
        meal_apply_end = request.form["meal_apply_end"]
        sleep_apply_start = request.form["sleep_apply_start"]
        sleep_apply_end = request.form["sleep_apply_end"]
        exchange_end = request.form["exchange_end"]

        cur.execute("""
            INSERT INTO week_settings (
                month, week,
                meal_apply_start, meal_apply_end,
                sleep_apply_start, sleep_apply_end,
                exchange_end
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(month, week) DO UPDATE SET
                meal_apply_start=excluded.meal_apply_start,
                meal_apply_end=excluded.meal_apply_end,
                sleep_apply_start=excluded.sleep_apply_start,
                sleep_apply_end=excluded.sleep_apply_end,
                exchange_end=excluded.exchange_end
        """, (
            month, week,
            meal_apply_start, meal_apply_end,
            sleep_apply_start, sleep_apply_end,
            exchange_end
        ))
        db.commit()

    cur.execute("""
        SELECT month, week,
               meal_apply_start, meal_apply_end,
               sleep_apply_start, sleep_apply_end,
               exchange_end
        FROM week_settings
        ORDER BY month, week
    """)
    rows = cur.fetchall()
    db.close()

    return render_template("admin_periods.html", rows=rows)


@app.route("/admin/slots", methods=["GET", "POST"])
def admin_slots():
    if session.get("admin") != 1:
        return "관리자만 접근 가능"

    db = get_db()
    cur = db.cursor()

    if request.method == "POST":
        kind = request.form["kind"]
        month = int(request.form["month"])
        week = int(request.form["week"])
        slot_date = request.form["slot_date"].strip()
        weekday = weekday_kr_from_date(slot_date)

        if kind == "meal":
            meal_type = request.form["meal_type"]
            cur.execute("""
                INSERT INTO meal_slots (month, week, slot_date, weekday, meal_type)
                VALUES (?, ?, ?, ?, ?)
            """, (month, week, slot_date, weekday, meal_type))
        else:
            cur.execute("""
                INSERT INTO sleepout_slots (month, week, slot_date, weekday)
                VALUES (?, ?, ?, ?)
            """, (month, week, slot_date, weekday))

        db.commit()

    q_month = request.args.get("month", type=int)
    q_week = request.args.get("week", type=int)

    meal_slots = []
    sleep_slots = []
    if q_month and q_week:
        meal_slots = fetch_meal_slots(db, q_month, q_week)
        sleep_slots = fetch_sleep_slots(db, q_month, q_week)

    db.close()
    return render_template("admin_slots.html", q_month=q_month, q_week=q_week, meal_slots=meal_slots, sleep_slots=sleep_slots)


@app.route("/admin/slots/delete", methods=["POST"])
def admin_slots_delete():
    if session.get("admin") != 1:
        return "관리자만 접근 가능"

    kind = request.form["kind"]
    slot_id = int(request.form["slot_id"])
    month = int(request.form["month"])
    week = int(request.form["week"])

    db = get_db()
    cur = db.cursor()

    if kind == "meal":
        cur.execute("DELETE FROM meal_requests WHERE slot_id=?", (slot_id,))
        cur.execute("DELETE FROM meal_slots WHERE id=?", (slot_id,))
    else:
        cur.execute("DELETE FROM sleepout_requests WHERE slot_id=?", (slot_id,))
        cur.execute("DELETE FROM sleepout_slots WHERE id=?", (slot_id,))

    db.commit()
    db.close()
    return redirect(f"/admin/slots?month={month}&week={week}")


@app.route("/admin/week_restrict", methods=["GET", "POST"])
def admin_week_restrict():
    if session.get("admin") != 1:
        return "관리자만 접근 가능"

    db = get_db()
    cur = db.cursor()

    if request.method == "POST":
        month = int(request.form["month"])
        week = int(request.form["week"])
        student_id = request.form["student_id"].strip()
        restricted = 1 if request.form.get("restricted") else 0

        cur.execute("SELECT 1 FROM users WHERE student_id=?", (student_id,))
        if not cur.fetchone():
            db.close()
            return "해당 교번이 users에 없습니다. 먼저 학생을 추가하세요."

        cur.execute("""
            INSERT INTO week_restrictions (month, week, student_id, restricted)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(month, week, student_id) DO UPDATE SET
                restricted=excluded.restricted
        """, (month, week, student_id, restricted))
        db.commit()

    cur.execute("""
        SELECT month, week, student_id, restricted
        FROM week_restrictions
        ORDER BY month, week, student_id
    """)
    rows = cur.fetchall()
    db.close()
    return render_template("admin_week_restrict.html", rows=rows)


@app.route("/admin/summary")
def admin_summary():
    if session.get("admin") != 1:
        return "관리자만 접근 가능"

    month = request.args.get("month", type=int)
    week = request.args.get("week", type=int)

    meal_rows = []
    sleep_rows = []

    if month and week:
        db = get_db()
        cur = db.cursor()

        cur.execute("""
            SELECT ms.slot_date, ms.weekday, ms.meal_type, COUNT(mr.id)
            FROM meal_slots ms
            LEFT JOIN meal_requests mr ON mr.slot_id = ms.id
            WHERE ms.month=? AND ms.week=?
            GROUP BY ms.id
        """, (month, week))
        tmp = cur.fetchall()
        tmp.sort(key=lambda r: (r[0], meal_order(r[2])))

        for slot_date, weekday, meal_type_, cnt in tmp:
            meal_rows.append({
                "slot_date": slot_date,
                "weekday": weekday,
                "label": f"{weekday}{meal_type_}",
                "count": cnt
            })

        cur.execute("""
            SELECT ss.slot_date, ss.weekday, COUNT(sr.id)
            FROM sleepout_slots ss
            LEFT JOIN sleepout_requests sr ON sr.slot_id = ss.id
            WHERE ss.month=? AND ss.week=?
            GROUP BY ss.id
            ORDER BY ss.slot_date
        """, (month, week))
        for slot_date, weekday, cnt in cur.fetchall():
            sleep_rows.append({
                "slot_date": slot_date,
                "weekday": weekday,
                "count": cnt
            })

        db.close()

    return render_template("admin_summary.html", month=month, week=week, meal_rows=meal_rows, sleep_rows=sleep_rows)


if __name__ == "__main__":
    app.run(debug=True)