from datetime import date
import os
import uuid
from werkzeug.utils import secure_filename
import json
from multiprocessing.dummy import connection
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from notification_service import send_parent_email
from ai_service import generate_ai_response, generate_notes
from database_service import (
    answer_database_question,
    save_chat_history,
    get_chat_history,
    get_subject_names
)
import re
from flask import (
    Flask, jsonify, render_template, request,
    redirect, url_for, session,flash
)
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config
from db_config import get_db_connection

app = Flask(__name__)
app.config.from_object(Config)



@app.before_request
def require_login():
    if request.endpoint in {"login", "static", None}:
        return None

    if "user_id" not in session:
        if request.endpoint in {"generate_quiz", "assistant_chat"}:
            return jsonify(error="Please sign in to use this feature."), 401

        return redirect(url_for("login"))

    # Restrict student accounts to Student Portal pages
    if session.get("role") == "student":

        allowed_student_endpoints = {
            "student_dashboard",
            "student_profile",
            "student_marks",
            "student_attendance",
            "student_timetable",
            "student_quizzes",
"generate_quiz",
"logout"
        }

        if request.endpoint not in allowed_student_endpoints:
            if request.path.startswith("/api/"):
                return jsonify(
                    error="You are not authorized to access this feature."
                ), 403

            return redirect(url_for("student_dashboard"))

def _build_timetable(
    subjects, days, periods_per_day, sessions_per_subject, classrooms
):
    total_sessions = len(subjects) * sessions_per_subject

    if sessions_per_subject > len(days):
        raise ValueError(
            "Classes per subject cannot exceed the number of teaching days."
        )

    if total_sessions > len(days) * periods_per_day:
        raise ValueError(
            "There are not enough weekly periods for the selected subjects."
        )

    available_rooms = [
        room for room in classrooms
        if room["is_available"]
    ]

    if not available_rooms:
        raise ValueError("No classrooms are currently available.")

    timetable = [
        {"day": day, "slots": [None] * periods_per_day}
        for day in days
    ]

    day_loads = [0] * len(days)
    period_loads = [0] * periods_per_day

    subject_days = {
        subject["subject_id"]: set()
        for subject in subjects
    }

    faculty_slots = set()
    room_slots = set()
    scheduled = []

    ordered_subjects = sorted(
        subjects,
        key=lambda subject: (
            str(subject["subject_name"]).casefold(),
            subject["subject_id"]
        )
    )

    for subject in ordered_subjects:
        for _ in range(sessions_per_subject):

            available = []

            for day_index in range(len(days)):
                if day_index in subject_days[subject["subject_id"]]:
                    continue

                for period_index in range(periods_per_day):
                    if timetable[day_index]["slots"][period_index] is not None:
                        continue

                    faculty_id = subject["faculty_id"]

                    if (
                        faculty_id is not None
                        and (faculty_id, day_index, period_index) in faculty_slots
                    ):
                        continue

                    for room in available_rooms:
                        room_id = room["room_id"]

                        if (room_id, day_index, period_index) in room_slots:
                            continue

                        available.append(
                            (day_index, period_index, room)
                        )

            if not available:
                raise ValueError(
                    "No conflict-free timetable could be generated. "
                    "Try adding rooms, days, or periods."
                )

            day_index, period_index, room = min(
                available,
                key=lambda slot: (
                    day_loads[slot[0]],
                    period_loads[slot[1]],
                    abs(
                        slot[1] - (periods_per_day - 1) / 2
                    ),
                    slot[0],
                    slot[1]
                )
            )

            faculty_id = subject["faculty_id"]
            room_id = room["room_id"]

            entry = {
                "subject": subject,
                "room": room,
                "day": days[day_index],
                "period": period_index + 1
            }

            timetable[day_index]["slots"][period_index] = entry
            scheduled.append(entry)

            subject_days[subject["subject_id"]].add(day_index)

            if faculty_id is not None:
                faculty_slots.add(
                    (faculty_id, day_index, period_index)
                )

            room_slots.add(
                (room_id, day_index, period_index)
            )

            day_loads[day_index] += 1
            period_loads[period_index] += 1

    return timetable

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        conn = None
        cursor = None

        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)

            cursor.execute(
                "SELECT * FROM users WHERE email = %s",
                (email,)
            )
            user = cursor.fetchone()

            if user and check_password_hash(
                user["password_hash"], password
            ):
                session.clear()
                session["user_id"] = user["id"]
                session["user_name"] = user["full_name"]
                session["role"] = user["role"]

                if user["role"] == "student":
                    return redirect(url_for("student_dashboard"))

                return redirect(url_for("home"))

            return render_template(
                "login.html",
                message="Invalid email or password."
            )

        except Exception as exc:
            app.logger.exception("Login attempt failed")

            message = (
                "Database is not configured. Set DB_PASSWORD and restart the app."
                if isinstance(exc, RuntimeError) and "DB_PASSWORD" in str(exc)
                else "Sign-in is temporarily unavailable. Please try again."
            )

            return render_template(
                "login.html",
                message=message
            )

        finally:
            if cursor is not None:
                cursor.close()
            if conn is not None:
                conn.close()

    return render_template("login.html")
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # Total students
        cursor.execute("SELECT COUNT(*) FROM students")
        student_count = cursor.fetchone()[0]

        # Total faculty
        cursor.execute("SELECT COUNT(*) FROM faculty")
        faculty_count = cursor.fetchone()[0]

        # Total subjects
        cursor.execute("SELECT COUNT(*) FROM subjects")
        subject_count = cursor.fetchone()[0]

        # Total attendance records
        cursor.execute("SELECT COUNT(*) FROM attendance")
        attendance_count = cursor.fetchone()[0]

        # Average attendance percentage
        cursor.execute("""
            SELECT COALESCE(
                SUM(attended_classes) * 100.0 /
                NULLIF(SUM(total_classes), 0), 0
            )
            FROM attendance
        """)
        average_attendance = round(float(cursor.fetchone()[0]), 2)

        # Total marks records
        cursor.execute("SELECT COUNT(*) FROM marks")
        marks_count = cursor.fetchone()[0]

        # Average marks percentage
        cursor.execute("""
            SELECT COALESCE(
                AVG((internal_marks / NULLIF(max_marks, 0)) * 100), 0
            )
            FROM marks
        """)
        average_marks = round(float(cursor.fetchone()[0]), 2)

        # Students requiring academic support
        cursor.execute("""
            SELECT COUNT(*)
            FROM students s
            WHERE EXISTS (
                SELECT 1
                FROM marks m
                WHERE m.student_id = s.student_id
                GROUP BY m.student_id
                HAVING AVG(
                    (m.internal_marks / NULLIF(m.max_marks, 0)) * 100
                ) < 40
            )
            OR EXISTS (
                SELECT 1
                FROM attendance a
                WHERE a.student_id = s.student_id
                GROUP BY a.student_id
                HAVING SUM(a.attended_classes) * 100.0 /
                       NULLIF(SUM(a.total_classes), 0) < 75
            )
        """)
        support_count = cursor.fetchone()[0]

        # Parent notification statistics
        cursor.execute("""
            SELECT
                COUNT(*),
                SUM(CASE
                    WHEN COALESCE(LOWER(email_status), 'pending')
                         IN ('sent', 'success', 'sent successfully')
                    THEN 1 ELSE 0
                END),
                SUM(CASE
                    WHEN COALESCE(LOWER(email_status), 'pending')
                         NOT IN ('sent', 'success', 'sent successfully')
                    THEN 1 ELSE 0
                END)
            FROM parent_notifications
        """)

        notification_stats = cursor.fetchone()

        notification_count = notification_stats[0] or 0
        emails_sent = notification_stats[1] or 0
        emails_pending = notification_stats[2] or 0

        return render_template(
            "dashboard.html",
            user_name=session.get("user_name", "Faculty"),
            student_count=student_count,
            faculty_count=faculty_count,
            subject_count=subject_count,
            attendance_count=attendance_count,
            marks_count=marks_count,
            support_count=support_count,
            average_attendance=average_attendance,
            average_marks=average_marks,
            today_label=date.today().strftime("%A, %d %B %Y"),
            notification_count=notification_count,
            emails_sent=emails_sent,
            emails_pending=emails_pending
        )

    except Exception:
        app.logger.exception("Dashboard loading failed")
        return (
            "Dashboard could not load. Check the Flask terminal for details.",
            500
        )

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()

@app.route("/student/dashboard")
def student_dashboard():

    if session.get("role") != "student":
        return redirect(url_for("home"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Get the logged-in student's details
        cursor.execute("""
            SELECT
                s.student_id,
                s.name,
                s.roll_number,
                s.department,
                s.semester,
                s.email
            FROM users u
            JOIN students s ON u.student_id = s.student_id
            WHERE u.id = %s
              AND u.role = 'student'
        """, (session["user_id"],))

        student = cursor.fetchone()

        if not student:
            return "Student account is not linked correctly.", 404

        # Count this student's marks records
        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM marks
            WHERE student_id = %s
        """, (student["student_id"],))

        marks_count = cursor.fetchone()["total"]

        # Count this student's attendance records
        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM attendance
            WHERE student_id = %s
        """, (student["student_id"],))

        attendance_count = cursor.fetchone()["total"]

        return render_template(
            "student_dashboard.html",
            student=student,
            marks_count=marks_count,
            attendance_count=attendance_count
        )

    except Exception:
        app.logger.exception("Student dashboard loading failed")
        return "Student dashboard could not load.", 500

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()
@app.route("/student/marks")
def student_marks():

    if session.get("role") != "student":
        return redirect(url_for("home"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT s.student_id
            FROM users u
            JOIN students s ON u.student_id = s.student_id
            WHERE u.id = %s
              AND u.role = 'student'
        """, (session["user_id"],))

        student = cursor.fetchone()

        if not student:
            return "Student account not found.", 404

        cursor.execute("""
            SELECT
                subject,
                internal_marks,
                exam_type,
                max_marks,
                exam_date
            FROM marks
            WHERE student_id = %s
            ORDER BY exam_date DESC
        """, (student["student_id"],))

        marks = cursor.fetchall()

        return render_template(
            "student_marks.html",
            marks=marks
        )

    except Exception:
        app.logger.exception("Student marks loading failed")
        return "Unable to load marks.", 500

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()
@app.route("/student/attendance")
def student_attendance():

    if session.get("role") != "student":
        return redirect(url_for("home"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Identify the logged-in student
        cursor.execute("""
            SELECT s.student_id
            FROM users u
            JOIN students s ON u.student_id = s.student_id
            WHERE u.id = %s
              AND u.role = 'student'
        """, (session["user_id"],))

        student = cursor.fetchone()

        if not student:
            return "Student account not found.", 404

        # Get attendance subject-wise
        cursor.execute("""
            SELECT
                subject,
                SUM(total_classes) AS total_classes,
                SUM(attended_classes) AS attended_classes,
                ROUND(
                    SUM(attended_classes) * 100.0 /
                    NULLIF(SUM(total_classes), 0), 2
                ) AS percentage
            FROM attendance
            WHERE student_id = %s
            GROUP BY subject
            ORDER BY subject
        """, (student["student_id"],))

        attendance = cursor.fetchall()

        return render_template(
            "student_attendance.html",
            attendance=attendance
        )

    except Exception:
        app.logger.exception("Student attendance loading failed")
        return "Unable to load attendance.", 500

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()
@app.route("/student/profile")
def student_profile():

    if session.get("role") != "student":
        return redirect(url_for("home"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                s.student_id,
                s.name,
                s.roll_number,
                s.department,
                s.semester,
                s.email,
                s.parent_name,
                s.parent_email,
                s.parent_phone
            FROM users u
            JOIN students s ON u.student_id = s.student_id
            WHERE u.id = %s
              AND u.role = 'student'
        """, (session["user_id"],))

        student = cursor.fetchone()

        if not student:
            return "Student profile not found.", 404

        return render_template(
            "student_profile.html",
            student=student
        )

    except Exception:
        app.logger.exception("Student profile loading failed")
        return "Unable to load student profile.", 500

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()

@app.route("/student/timetable")
def student_timetable():
    if session.get("role") != "student":
        return redirect(url_for("home"))

    connection = None
    cursor = None
    student = None
    entries = []
    generation = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True, buffered=True)

        # Get the logged-in student's department and semester
        cursor.execute("""
            SELECT s.student_id, s.name, s.department, s.semester
            FROM users u
            JOIN students s ON u.student_id = s.student_id
            WHERE u.id = %s AND u.role = 'student'
        """, (session["user_id"],))

        student = cursor.fetchone()

        if not student:
            return "Student account not found.", 404

        # Find the latest timetable for this department and semester
        cursor.execute("""
            SELECT tg.generation_id,
                   tg.days_count,
                   tg.periods_per_day,
                   tg.created_at
            FROM timetable_generations tg
            JOIN timetable_entries te
                ON tg.generation_id = te.generation_id
            WHERE te.department = %s
              AND te.semester = %s
            ORDER BY tg.generation_id DESC
            LIMIT 1
        """, (student["department"], student["semester"]))

        generation = cursor.fetchone()

        if generation:
            cursor.execute("""
                SELECT te.day_name,
                       te.period_number,
                       sub.subject_name,
                       sub.subject_code,
                       f.name AS faculty_name,
                       c.room_name
                FROM timetable_entries te
                JOIN subjects sub
                    ON te.subject_id = sub.subject_id
                LEFT JOIN faculty f
                    ON te.faculty_id = f.faculty_id
                JOIN classrooms c
                    ON te.room_id = c.room_id
                WHERE te.generation_id = %s
                ORDER BY
                    FIELD(
                        te.day_name,
                        'Monday', 'Tuesday', 'Wednesday',
                        'Thursday', 'Friday', 'Saturday', 'Sunday'
                    ),
                    te.period_number
            """, (generation["generation_id"],))

            entries = cursor.fetchall()

    except Exception:
        app.logger.exception("Student timetable loading failed")
        return "Unable to load the student timetable.", 500

    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    return render_template(
        "student_timetable.html",
        student=student,
        entries=entries,
        generation=generation
    )


@app.route("/students", methods=["GET", "POST"])
def students():
    if "user_id" not in session:
        return redirect(url_for("login"))

    message = ""
    error = False
    form_values = {}

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        roll_number = request.form.get("roll_number", "").strip()
        email = request.form.get("email", "").strip() or None
        department = request.form.get("department", "").strip()
        semester = request.form.get("semester", "").strip()

        # Parent details
        parent_name = request.form.get("parent_name", "").strip() or None
        parent_phone = request.form.get("parent_phone", "").strip() or None
        parent_email = request.form.get("parent_email", "").strip() or None

        form_values = {
            "name": name,
            "roll_number": roll_number,
            "email": email or "",
            "department": department,
            "semester": semester,
            "parent_name": parent_name or "",
            "parent_phone": parent_phone or "",
            "parent_email": parent_email or ""
        }

        if not name or not roll_number or not department or not semester:
            message = "Please fill in all required fields."
            error = True
        else:
            conn = None
            cursor = None

            try:
                semester_number = int(semester)

                conn = get_db_connection()
                cursor = conn.cursor()

                cursor.execute(
                    """
                    INSERT INTO students
                        (name, roll_number, email, department, semester,
                         parent_name, parent_phone, parent_email)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        name,
                        roll_number,
                        email,
                        department,
                        semester_number,
                        parent_name,
                        parent_phone,
                        parent_email
                    )
                )

                conn.commit()
                message = "Student added successfully!"

            except Exception:
                if conn is not None:
                    conn.rollback()
                app.logger.exception("Could not add student")
                message = "Could not add student. Check the Flask terminal."
                error = True

            finally:
                if cursor is not None:
                    cursor.close()
                if conn is not None:
                    conn.close()

    conn = None
    cursor = None
    student_list = []

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT student_id, name, roll_number, email,
                   department, semester,
                   parent_name, parent_phone, parent_email
            FROM students
            ORDER BY student_id DESC
            """
        )
        student_list = cursor.fetchall()

    except Exception:
        app.logger.exception("Could not retrieve students")
        if not message:
            message = "Could not load student records."
            error = True

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    return render_template(
        "students.html",
        message=message,
        error=error,
        form_values=form_values,
        student_list=student_list
    )
    


@app.route("/edit_student/<int:student_id>", methods=["GET", "POST"])
def edit_student(student_id):

    if session.get("role") not in {"admin", "faculty"}:
        flash("You are not authorized to edit student details.", "error")
        return redirect(url_for("home"))

    conn = None
    cursor = None
    new_file_path = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Get existing student details
        cursor.execute(
            "SELECT * FROM students WHERE student_id = %s",
            (student_id,)
        )
        student = cursor.fetchone()

        if not student:
            flash("Student not found.", "error")
            return redirect(url_for("students"))

        if request.method == "POST":

            parent_name = request.form.get(
                "parent_name", ""
            ).strip() or None

            parent_phone = request.form.get(
                "parent_phone", ""
            ).strip() or None

            parent_email = request.form.get(
                "parent_email", ""
            ).strip() or None

            uploaded_file = request.files.get("profile_picture")
            remove_picture = request.form.get("remove_picture") == "yes"

            old_picture = student.get("profile_picture")
            updated_picture = old_picture

            # Do not allow upload and removal together
            if uploaded_file and uploaded_file.filename and remove_picture:
                flash("Please upload a picture or remove the current picture, not both.", "error")
                return redirect(url_for("edit_student", student_id=student_id))

            # Handle new profile picture
            if uploaded_file and uploaded_file.filename:

                # Maximum upload size: 2 MB
                if request.content_length and request.content_length > 2 * 1024 * 1024:
                    flash("Image size must be less than 2 MB.", "error")
                    return redirect(url_for("edit_student", student_id=student_id))

                filename = secure_filename(uploaded_file.filename)
                extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

                allowed_extensions = {"jpg", "jpeg", "png", "webp"}

                if extension not in allowed_extensions:
                    flash("Only JPG, JPEG, PNG and WEBP images are allowed.", "error")
                    return redirect(url_for("edit_student", student_id=student_id))

                # Generate a unique filename
                new_filename = f"{uuid.uuid4().hex}.{extension}"

                upload_folder = os.path.join(
                    app.root_path, "static", "uploads"
                )

                os.makedirs(upload_folder, exist_ok=True)
                print("UPLOAD FOLDER:", upload_folder)

                new_file_path = os.path.join(
                    upload_folder, new_filename
                )

                uploaded_file.save(new_file_path)
                updated_picture = new_filename

            # Handle picture removal
            elif remove_picture:
                updated_picture = None

            # Update student details
            cursor.execute("""
                UPDATE students
                SET parent_name = %s,
                    parent_phone = %s,
                    parent_email = %s,
                    profile_picture = %s
                WHERE student_id = %s
            """, (
                parent_name,
                parent_phone,
                parent_email,
                updated_picture,
                student_id
            ))

            conn.commit()

            # Delete old picture only after successful database update
            if old_picture and old_picture != updated_picture:
                safe_old_name = os.path.basename(old_picture)

                if safe_old_name == old_picture:
                    old_path = os.path.join(
                        app.root_path,
                        "static",
                        "uploads",
                        safe_old_name
                    )

                    if os.path.isfile(old_path):
                        os.remove(old_path)

            flash("Student details updated successfully!", "success")
            return redirect(url_for("students"))

        return render_template(
            "edit_student.html",
            student=student
        )

    except Exception:
        if conn is not None:
            conn.rollback()

        # Remove newly uploaded file if database update fails
        if new_file_path and os.path.isfile(new_file_path):
            os.remove(new_file_path)

        app.logger.exception("Could not update student details")
        flash("Could not update student details.", "error")
        return redirect(url_for("students"))

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()

@app.route("/attendance", methods=["GET", "POST"])
def attendance():
    if "user_id" not in session:
        return redirect(url_for("login"))

    message = ""
    error = False
    form_values = {}
    conn = None
    cursor = None
    student_list = []
    subject_list = []
    attendance_list = []

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        if request.method == "POST":
            student_id = request.form.get("student_id", "").strip()
            subject = request.form.get("subject", "").strip()
            total_classes = request.form.get("total_classes", "").strip()
            attended_classes = request.form.get("attended_classes", "").strip()
            form_values = {
                "student_id": student_id,
                "subject": subject,
                "total_classes": total_classes,
                "attended_classes": attended_classes
            }

            if not all([
                student_id,
                subject,
                total_classes,
                attended_classes
            ]):
                message = "Please fill in all fields."
                error = True
            else:
                try:
                    student_id = int(student_id)
                    total_classes = int(total_classes)
                    attended_classes = int(attended_classes)

                    if total_classes < 1:
                        raise ValueError(
                            "Total classes must be at least 1."
                        )

                    if attended_classes < 0 or attended_classes > total_classes:
                        raise ValueError(
                            "Classes attended must be between 0 and total classes."
                        )

                    cursor.execute(
                        """
                        SELECT attendance_id
                        FROM attendance
                        WHERE student_id = %s AND subject = %s
                        """,
                        (student_id, subject)
                    )
                    existing_record = cursor.fetchone()

                    if existing_record:
                        cursor.execute(
                            """
                            UPDATE attendance
                            SET total_classes = %s,
                                attended_classes = %s,
                                marked_by = %s
                            WHERE student_id = %s AND subject = %s
                            """,
                            (
                                total_classes,
                                attended_classes,
                                session["user_id"],
                                student_id,
                                subject
                            )
                        )
                    else:
                        cursor.execute(
                            """
                            INSERT INTO attendance
                                (student_id, subject, total_classes,
                                 attended_classes, marked_by)
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                student_id,
                                subject,
                                total_classes,
                                attended_classes,
                                session["user_id"]
                            )
                        )

                    conn.commit()
                    message = "Attendance summary saved successfully!"

                    # Check parent attendance notification
                    try:
                        attendance_percentage = (
                            attended_classes / total_classes
                        ) * 100

                        if attendance_percentage < 75:
                            cursor.execute(
                                """
                                SELECT name, parent_email
                                FROM students
                                WHERE student_id = %s
                                """,
                                (student_id,)
                            )
                            student = cursor.fetchone()

                            if student and student["parent_email"]:
                                cursor.execute(
                                    """
                                    SELECT notification_id
                                    FROM parent_notifications
                                    WHERE student_id = %s
                                      AND alert_type = 'attendance'
                                      AND subject = %s
                                      AND email_status = 'sent'
                                    """,
                                    (student_id, subject)
                                )

                                previous_alert = cursor.fetchone()

                                if not previous_alert:
                                    email_subject = "Low Attendance Alert"

                                    email_message = f"""
Dear Parent,

Your child, {student['name']}, has low attendance.

Subject: {subject}
Attendance: {attended_classes}/{total_classes}
Attendance Percentage: {attendance_percentage:.2f}%

The required attendance is 75%.

Regards,
Smart Faculty Assistant
"""

                                    success, result = send_parent_email(
                                        student["parent_email"],
                                        email_subject,
                                        email_message
                                    )

                                    email_status = (
                                        "sent" if success else "failed"
                                    )

                                    cursor.execute(
                                        """
                                        INSERT INTO parent_notifications
                                        (student_id, alert_type, subject,
                                         message, email_status, sms_status)
                                        VALUES (%s, %s, %s, %s, %s, %s)
                                        """,
                                        (
                                            student_id,
                                            "attendance",
                                            subject,
                                            email_message,
                                            email_status,
                                            "not_used"
                                        )
                                    )

                                    conn.commit()

                                    if success:
                                        message += " Parent email sent."
                                    else:
                                        message += " Parent email failed."
                                        app.logger.error(
                                            "Parent email failed: %s",
                                            result
                                        )

                    except Exception:
                        app.logger.exception(
                            "Parent attendance notification failed"
                        )
                except ValueError as exc:
                    message = str(exc)
                    error = True

        cursor.execute(
            """
            SELECT student_id, name, roll_number
            FROM students
            ORDER BY name
            """
        )
        student_list = cursor.fetchall()

        cursor.execute(
            """
            SELECT subject_id, subject_name
            FROM subjects
            ORDER BY subject_name
            """
        )
        subject_list = cursor.fetchall()

        cursor.execute(
            """
            SELECT s.name AS student_name,
                   a.subject,
                   a.total_classes,
                   a.attended_classes,
                   a.created_at
            FROM attendance a
            JOIN students s ON a.student_id = s.student_id
            ORDER BY a.attendance_id DESC
            """
        )
        attendance_list = cursor.fetchall()

    except Exception:
        if conn is not None:
            conn.rollback()

        app.logger.exception("Attendance operation failed")
        message = "Attendance could not be processed. Check the Flask terminal."
        error = True

    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    return render_template(
        "attendance.html",
        students=student_list,
        subjects=subject_list,
        attendance_records=attendance_list,
        message=message,
        error=error,
        form_values=form_values
    )

@app.route("/marks", methods=["GET", "POST"])
def marks():
    message = ""
    error = False
    form_values = {}
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if request.method == "POST":
            raw_student_id = request.form.get("student_id", "").strip()
            try:
                student_id = int(raw_student_id)
            except ValueError:
                student_id = None
            subject = request.form.get("subject", "").strip()
            exam_type = request.form.get("exam_type", "").strip()
            exam_date = request.form.get("exam_date", "").strip()
            raw_internal_marks = request.form.get("internal_marks", "")
            raw_max_marks = request.form.get("max_marks", "")
            form_values = {
                "student_id": raw_student_id,
                "subject": subject,
                "exam_type": exam_type,
                "exam_date": exam_date,
                "internal_marks": raw_internal_marks,
                "max_marks": raw_max_marks
            }

            try:
                internal_marks = float(raw_internal_marks)
                max_marks = float(raw_max_marks)
            except ValueError:
                internal_marks = -1
                max_marks = 0

            if (
                not student_id
                or not subject
                or not exam_type
                or not exam_date
                or max_marks <= 0
                or internal_marks < 0
                or internal_marks > max_marks
            ):
                message = (
                    "Please enter valid details. Marks obtained "
                    "cannot exceed maximum marks."
                )
                error = True

            else:
                cursor.execute(
                    "SELECT student_id FROM students WHERE student_id = %s",
                    (student_id,)
                )
                student = cursor.fetchone()

                if not student:
                    message = "Selected student was not found."
                    error = True
                else:
                    cursor.execute(
                        """
                        INSERT INTO marks
                        (student_id, subject, internal_marks, exam_type,
                         max_marks, exam_date, entered_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            student_id,
                            subject,
                            internal_marks,
                            exam_type,
                            max_marks,
                            exam_date,
                            session.get("user_id")
                        )
                    )

                    connection.commit()
                    message = "Student marks saved successfully!"

                    # Check parent email notification for low marks
                    try:
                        marks_percentage = (
                            internal_marks / max_marks
                        ) * 100

                        if marks_percentage < 40:

                            cursor.execute(
                                """
                                SELECT name, parent_email
                                FROM students
                                WHERE student_id = %s
                                """,
                                (student_id,)
                            )
                            student_details = cursor.fetchone()

                            if (
                                student_details
                                and student_details["parent_email"]
                            ):

                                # Check for an existing alert
                                cursor.execute(
                                    """
                                    SELECT notification_id
                                    FROM parent_notifications
                                    WHERE student_id = %s
                                      AND alert_type = 'marks'
                                      AND subject = %s
                                      AND email_status = 'sent'
                                      AND message LIKE %s
                                    """,
                                    (
                                        student_id,
                                        subject,
                                        f"%Exam Type: {exam_type}%"
                                    )
                                )

                                previous_alert = cursor.fetchone()

                                if not previous_alert:

                                    email_subject = "Low Marks Alert"

                                    email_message = f"""
Dear Parent,

This is to inform you that your child,
{student_details['name']}, has scored low marks.

Subject: {subject}
Exam Type: {exam_type}
Marks Obtained: {internal_marks}/{max_marks}
Percentage: {marks_percentage:.2f}%

The minimum expected percentage is 40%.

Please support your child in improving academic performance.

Regards,
Smart Faculty Assistant
"""

                                    success, result = send_parent_email(
                                        student_details["parent_email"],
                                        email_subject,
                                        email_message
                                    )

                                    email_status = (
                                        "sent" if success else "failed"
                                    )

                                    cursor.execute(
                                        """
                                        INSERT INTO parent_notifications
                                        (student_id, alert_type, subject,
                                         message, email_status, sms_status)
                                        VALUES (%s, %s, %s, %s, %s, %s)
                                        """,
                                        (
                                            student_id,
                                            "marks",
                                            subject,
                                            email_message,
                                            email_status,
                                            "not_used"
                                        )
                                    )

                                    connection.commit()

                                    if success:
                                        message += " Parent email sent."
                                    else:
                                        message += " Parent email failed."
                                        app.logger.error(
                                            "Parent marks email failed: %s",
                                            result
                                        )

                    except Exception:
                        app.logger.exception(
                            "Parent marks notification failed"
                        )

        cursor.execute(
            """
            SELECT student_id, name, roll_number
            FROM students
            ORDER BY name
            """
        )
        students = cursor.fetchall()

        cursor.execute(
            """
            SELECT s.name AS student_name,
                   m.subject,
                   m.exam_type,
                   m.internal_marks,
                   m.max_marks,
                   m.exam_date
            FROM marks m
            JOIN students s ON m.student_id = s.student_id
            ORDER BY m.mark_id DESC
            """
        )
        marks_records = cursor.fetchall()

    except Exception as e:
        if connection:
            connection.rollback()
        message = "Unable to process marks. Please check the error in the terminal."
        error = True
        print("Marks module error:", e)
        students = []
        marks_records = []

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

    return render_template(
        "marks.html",
        students=students,
        marks_records=marks_records,
        message=message,
        error=error,
        form_values=form_values
    )

def _analyze_student_performance(marks_pct, attendance_pct):
    low_marks = marks_pct is not None and marks_pct < 40
    low_attendance = attendance_pct is not None and attendance_pct < 75
    missing_marks = marks_pct is None
    missing_attendance = attendance_pct is None
    issues = []
    actions = []

    if missing_marks:
        issues.append("Marks not recorded")
        actions.append("Record assessment marks")
    elif low_marks:
        issues.append("Marks below 40% support threshold")
        actions.append("Review recent assessments and arrange subject support")
    elif marks_pct < 75:
        issues.append("Marks below 75% strong-performance target")
        actions.append("Monitor the next assessment and check in with the student")

    if missing_attendance:
        issues.append("Attendance not recorded")
        actions.append("Record attendance to complete the review")
    elif low_attendance:
        issues.append("Attendance below 75% support threshold")
        actions.append("Discuss attendance barriers and agree a follow-up")
    elif attendance_pct < 85:
        issues.append("Attendance below 85% strong-performance target")
        actions.append("Monitor attendance against the 85% target")

    if missing_marks or missing_attendance:
        prediction_result = "Insufficient Data"
    elif low_marks or low_attendance:
        prediction_result = "Needs Academic Support"
    elif marks_pct >= 75 and attendance_pct >= 85:
        prediction_result = "Strong Performance"
    else:
        prediction_result = "Satisfactory Performance"

    low_issue_count = int(low_marks) + int(low_attendance)
    if low_issue_count == 2:
        priority = "Urgent review"
        priority_order = 0
    elif low_issue_count == 1:
        priority = "Support review"
        priority_order = 1
    elif missing_marks or missing_attendance:
        priority = "Data incomplete"
        priority_order = 2
    elif marks_pct < 75 or attendance_pct < 85:
        priority = "Monitor"
        priority_order = 3
    else:
        priority = "On track"
        priority_order = 4

    return {
        "marks_percentage": round(float(marks_pct), 2) if marks_pct is not None else "N/A",
        "attendance_percentage": round(float(attendance_pct), 2) if attendance_pct is not None else "N/A",
        "prediction": prediction_result,
        "priority": priority,
        "priority_order": priority_order,
        "issues": issues or ["No threshold issues identified"],
        "next_step": "; ".join(actions) if actions else "Continue routine progress checks.",
        "low_marks": low_marks,
        "low_attendance": low_attendance,
        "missing_marks": missing_marks,
        "missing_attendance": missing_attendance
    }


def _build_performance_buckets(records):
    buckets = {}

    for record in records:
        marks_pct = record["marks_percentage"]
        attendance_pct = record["attendance_percentage"]
        if marks_pct is None or attendance_pct is None:
            continue

        marks_pct = float(marks_pct)
        attendance_pct = float(attendance_pct)
        marks_band = min(90, max(0, int(marks_pct // 10) * 10))
        attendance_band = min(90, max(0, int(attendance_pct // 10) * 10))
        key = (marks_band, attendance_band)
        bucket = buckets.setdefault(key, {
            "x": marks_band + 5,
            "y": attendance_band + 5,
            "marks_band": marks_band,
            "attendance_band": attendance_band,
            "count": 0,
            "support": 0,
            "urgent": 0,
            "monitor": 0
        })

        bucket["count"] += 1
        if marks_pct < 40 or attendance_pct < 75:
            bucket["support"] += 1
        if marks_pct < 40 and attendance_pct < 75:
            bucket["urgent"] += 1
        if (
            marks_pct >= 40
            and attendance_pct >= 75
            and (marks_pct < 75 or attendance_pct < 85)
        ):
            bucket["monitor"] += 1

    return [buckets[key] for key in sorted(buckets)]


@app.route("/prediction")
def prediction():
    connection = None
    cursor = None
    predictions = []
    message = ""
    performance_counts = {
        "Strong Performance": 0,
        "Satisfactory Performance": 0,
        "Needs Academic Support": 0,
        "Insufficient Data": 0
    }
    priority_counts = {
        "Urgent review": 0,
        "Support review": 0,
        "Data incomplete": 0,
        "Monitor": 0,
        "On track": 0
    }
    issue_counts = {
        "low_marks": 0,
        "low_attendance": 0,
        "missing_marks": 0,
        "missing_attendance": 0
    }
    chart_buckets = []

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                s.student_id,
                s.name,
                s.roll_number,
                m.marks_percentage,
                a.attendance_percentage
            FROM students s

            LEFT JOIN (
                SELECT
                    student_id,
                    AVG(
                        (internal_marks / NULLIF(max_marks, 0)) * 100
                    ) AS marks_percentage
                FROM marks
                GROUP BY student_id
            ) m ON s.student_id = m.student_id

            LEFT JOIN (
                SELECT
                    student_id,
                    (SUM(attended_classes) /
                     NULLIF(SUM(total_classes), 0)) * 100
                     AS attendance_percentage
                FROM attendance
                GROUP BY student_id
            ) a ON s.student_id = a.student_id

            ORDER BY s.name
        """)

        records = cursor.fetchall()
        chart_buckets = _build_performance_buckets(records)

        for record in records:
            marks_pct = record["marks_percentage"]
            attendance_pct = record["attendance_percentage"]
            analysis = _analyze_student_performance(marks_pct, attendance_pct)
            student = {
                "student_id": record["student_id"],
                "name": record["name"],
                "roll_number": record["roll_number"]
            }
            student.update(analysis)
            predictions.append(student)

        for student in predictions:
            category = student["prediction"]
            if category in performance_counts:
                performance_counts[category] += 1
            priority_counts[student["priority"]] += 1
            for issue in issue_counts:
                issue_counts[issue] += int(student[issue])

        predictions.sort(
            key=lambda student: (student["priority_order"], student["name"].casefold())
        )

        if not predictions:
            message = "Add students to view performance results."

    except Exception as e:
        print("Prediction module error:", e)
        message = "Unable to load predictions. Check the terminal for details."

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

    return render_template(
    "prediction.html",
    predictions=predictions,
    message=message,
    performance_counts=performance_counts,
    priority_counts=priority_counts,
    issue_counts=issue_counts,
    chart_buckets=chart_buckets
)

@app.route("/faculty", methods=["GET", "POST"])
def faculty():
    connection = None
    cursor = None
    message = ""
    error = False
    form_values = {}

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip()
            department = request.form.get("department", "").strip()
            designation = request.form.get("designation", "").strip()
            phone = request.form.get("phone", "").strip()
            password = request.form.get("password", "")
            form_values = {
                "name": name,
                "email": email,
                "department": department,
                "designation": designation,
                "phone": phone
            }

            if not all([
                name, email, department, designation, phone, password
            ]):
                message = "Please fill in all fields."
                error = True

            elif len(password) < 8:
                message = "Password must contain at least 8 characters."
                error = True

            else:
                password_hash = generate_password_hash(password)

                cursor.execute(
                    """
                    INSERT INTO faculty
                    (name, email, department, password_hash,
                     designation, phone)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        name, email, department, password_hash,
                        designation, phone
                    )
                )

                connection.commit()
                message = "Faculty registered successfully!"

        cursor.execute(
            """
            SELECT faculty_id, name, email, department,
                   designation, phone
            FROM faculty
            ORDER BY faculty_id DESC
            """
        )
        faculty_records = cursor.fetchall()

    
    except Exception as e:
        if connection:
            connection.rollback()

        import traceback
        traceback.print_exc()

        message = f"Faculty error: {type(e).__name__}: {e}"
        error = True
        faculty_records = []


    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return render_template(
        "faculty.html",
        faculty_records=faculty_records,
        message=message,
        error=error,
        form_values=form_values
    )

@app.route("/subjects", methods=["GET", "POST"])
def subjects():
    connection = None
    cursor = None
    message = ""
    error = False
    form_values = {}
    faculty_records = []
    subject_records = []

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if request.method == "POST":
            subject_code = request.form.get("subject_code", "").strip()
            subject_name = request.form.get("subject_name", "").strip()
            department = request.form.get("department", "").strip()
            faculty_id = request.form.get("faculty_id", type=int)
            semester_value = request.form.get("semester", "").strip()
            form_values = {
                "subject_code": subject_code,
                "subject_name": subject_name,
                "department": department,
                "faculty_id": request.form.get("faculty_id", "").strip(),
                "semester": semester_value
            }

            try:
                semester = int(semester_value)
            except ValueError:
                semester = 0

            if (
                not subject_code
                or not subject_name
                or not department
                or not faculty_id
                or semester < 1
                or semester > 12
            ):
                message = "Please enter valid details in all fields."
                error = True
            else:
                cursor.execute(
                    "SELECT faculty_id FROM faculty WHERE faculty_id = %s",
                    (faculty_id,)
                )
                faculty_member = cursor.fetchone()

                if not faculty_member:
                    message = "Please select an existing faculty member."
                    error = True
                else:
                    cursor.execute(
                        """
                        INSERT INTO subjects
                        (subject_code, subject_name, department,
                         semester, faculty_id)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            subject_code, subject_name, department,
                            semester, faculty_id
                        )
                    )
                    connection.commit()
                    message = "Subject added successfully!"

        cursor.execute("""
            SELECT faculty_id, name, department
            FROM faculty
            ORDER BY name
        """)
        faculty_records = cursor.fetchall()

        cursor.execute("""
            SELECT sub.subject_code, sub.subject_name,
                   sub.department, sub.semester,
                   f.name AS faculty_name
            FROM subjects sub
            LEFT JOIN faculty f ON sub.faculty_id = f.faculty_id
            ORDER BY sub.subject_id DESC
        """)
        subject_records = cursor.fetchall()

    except Exception as e:
        if connection:
            connection.rollback()

        print("Subject module error:", e)

        if "Duplicate entry" in str(e):
            message = "This subject code may already be registered."
        else:
            message = (
                "Unable to process subject details. "
                "Check the terminal for the error."
            )

        error = True

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

    return render_template(
        "subjects.html",
        faculty_records=faculty_records,
        subject_records=subject_records,
        message=message,
        error=error,
        form_values=form_values
    )


@app.route("/timetable", methods=["GET", "POST"])
def timetable():
    connection = None
    cursor = None
    departments = []
    semesters = []
    generated_timetable = None
    message = ""
    error = False
    values = {
        "department": request.form.get("department", "").strip(),
        "semester": request.form.get("semester", "").strip(),
        "days": request.form.get("days", "5").strip(),
        "periods_per_day": request.form.get("periods_per_day", "6").strip(),
        "sessions_per_subject": request.form.get(
            "sessions_per_subject", "3"
        ).strip()
    }

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True, buffered=True)     
        cursor.execute("""
            SELECT DISTINCT department
            FROM subjects
            WHERE department IS NOT NULL AND department <> ''
            ORDER BY department
        """)
        departments = cursor.fetchall()

        cursor.execute("""
            SELECT DISTINCT department, semester
            FROM subjects
            WHERE semester IS NOT NULL
            ORDER BY department, semester
        """)
        semesters = cursor.fetchall()

        if request.method == "POST":
            try:
                days_count = int(values["days"])
                periods_per_day = int(values["periods_per_day"])
                sessions_per_subject = int(values["sessions_per_subject"])
                semester = int(values["semester"])
            except (TypeError, ValueError):
                raise ValueError("Choose valid timetable settings.")

            if days_count not in range(1, 8):
                raise ValueError("Teaching days must be between 1 and 7.")
            if periods_per_day not in range(1, 13):
                raise ValueError("Periods per day must be between 1 and 12.")
            if sessions_per_subject not in range(1, 7):
                raise ValueError("Classes per subject must be between 1 and 6.")
            if values["department"] not in {
                item["department"] for item in departments
            }:
                raise ValueError("Choose a department that has registered subjects.")
            if semester not in {
                item["semester"] for item in semesters
                if item["department"] == values["department"]
            }:
                raise ValueError("Choose a valid semester for this department.")

            cursor.execute(
                """
                SELECT sub.subject_id, sub.subject_code, sub.subject_name,
                       sub.faculty_id, f.name AS faculty_name
                FROM subjects sub
                LEFT JOIN faculty f ON sub.faculty_id = f.faculty_id
                WHERE sub.department = %s AND sub.semester = %s
                ORDER BY sub.subject_name, sub.subject_id
                """,
                (values["department"], semester)
            )
            subject_records = cursor.fetchall()
            if not subject_records:
                raise ValueError(
                    "No subjects are registered for this department and semester."
                )

            days = [
                "Monday", "Tuesday", "Wednesday", "Thursday",
                "Friday", "Saturday", "Sunday"
            ][:days_count]
            
            cursor.execute("""
                SELECT room_id, room_name, room_type, capacity, is_available
                FROM classrooms
                WHERE is_available = TRUE
                ORDER BY room_name
            """)

            classrooms = cursor.fetchall()

            

            generated_timetable = _build_timetable(
                subject_records,
                days,
                periods_per_day,
                sessions_per_subject,
                classrooms
            )

            # Save timetable generation details
            cursor.execute("""
                INSERT INTO timetable_generations
                (generated_by, days_count, periods_per_day, sessions_per_subject)
                VALUES (%s, %s, %s, %s)
            """, (
                session.get("user_id"),
                days_count,
                periods_per_day,
                sessions_per_subject
            ))

            generation_id = cursor.lastrowid

            # Save each scheduled class
            for day_data in generated_timetable:
                day_name = day_data["day"]

                for entry in day_data["slots"]:
                    if entry is None:
                        continue

                    subject = entry["subject"]
                    room = entry["room"]

                    cursor.execute("""
                        INSERT INTO timetable_entries
                        (
                            generation_id,
                            department,
                            semester,
                            day_name,
                            period_number,
                            subject_id,
                            faculty_id,
                            room_id
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """, (
                        generation_id,
                        values["department"],
                        semester,
                        day_name,
                        entry["period"],
                        subject["subject_id"],
                        subject["faculty_id"],
                        room["room_id"]
                    ))

            connection.commit()

            message = (
                f"Generated a timetable for {len(subject_records)} subjects "
                f"across {days_count} days."
            )

    except ValueError as exc:
        if connection is not None:
            connection.rollback()
        message = str(exc)
        error = True

    except Exception:
        if connection is not None:
            connection.rollback()
        app.logger.exception("Timetable generation failed")
        message = "Unable to generate the timetable. Check the Flask terminal for details."
        error = True

    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    return render_template(
        "timetable.html",
        departments=departments,
        semesters=semesters,
        timetable=generated_timetable,
        message=message,
        error=error,
        values=values
    )


def _validate_quiz_result(result, expected_count):
    if not isinstance(result, dict) or not isinstance(result.get("questions"), list):
        raise ValueError("The AI provider did not return a valid quiz.")

    questions = result["questions"]
    if len(questions) != expected_count:
        raise ValueError(
            "The AI provider returned an incomplete quiz. Please generate it again."
        )

    validated = []
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("The AI provider returned an invalid question.")

        prompt = question.get("question")
        options = question.get("options")
        answer_index = question.get("correct_answer")
        explanation = question.get("explanation", "")
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt) > 1000
            or not isinstance(options, list)
            or len(options) != 4
            or len({
                option.strip().casefold()
                for option in options
                if isinstance(option, str)
            }) != 4
            or any(
                not isinstance(option, str)
                or not option.strip()
                or len(option) > 500
                for option in options
            )
            or isinstance(answer_index, bool)
            or not isinstance(answer_index, int)
            or answer_index not in range(4)
            or not isinstance(explanation, str)
            or len(explanation) > 1500
        ):
            raise ValueError("The AI provider returned an invalid question.")

        validated.append({
            "question": prompt.strip(),
            "options": [option.strip() for option in options],
            "correct_answer": answer_index,
            "explanation": explanation.strip()
        })

    return validated






@app.route("/assistant")
def assistant():
    return render_template(
        "assistant.html",
        ai_configured=bool(app.config["AI_API_KEY"])
    )


@app.route("/api/assistant/chat", methods=["POST"])
def assistant_chat():
    # Validate request size
    if request.content_length is not None and request.content_length > 32768:
        return jsonify(
            error="The conversation is too long. Start a new chat."
        ), 413

    body = request.get_json(silent=True)

    if not isinstance(body, dict):
        return jsonify(error="Send a valid JSON request."), 400

    message = body.get("message")

    if not isinstance(message, str) or not message.strip():
        return jsonify(error="Enter a message to continue."), 400

    if len(message) > 2000:
        return jsonify(
            error="Messages must be 2,000 characters or fewer."
        ), 400

    # Validate conversation history
    history = body.get("history", [])

    if not isinstance(history, list) or len(history) > 10:
        return jsonify(error="Conversation history is invalid."), 400

    for item in history:
        if (
            not isinstance(item, dict)
            or item.get("role") not in {"user", "assistant"}
            or not isinstance(item.get("content"), str)
            or not item["content"].strip()
            or len(item["content"]) > 2000
        ):
            return jsonify(error="Conversation history is invalid."), 400
        # Answer database questions directly without using Gemini
    database_answer = answer_database_question(message)

    if database_answer is not None:
        save_chat_history(session["user_id"], message, database_answer)
        return jsonify(answer=database_answer)

    # Use Gemini for other questions
    answer = generate_ai_response(message, history)

    # Save the conversation in MySQL
    save_chat_history(session["user_id"], message, answer)

    return jsonify(answer=answer)
@app.route("/chat-history")
def chat_history():
    if "user_id" not in session:
        return redirect(url_for("login"))

    history = get_chat_history(session["user_id"])

    return render_template(
        "chat_history.html",
        history=history
    )
    
@app.route("/quiz-generator")
def quiz_generator():
    connection = None
    cursor = None
    subjects = []
    error_message = ""

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True, buffered=True)
        cursor.execute("""
            SELECT subject_id, subject_code, subject_name, department, semester
            FROM subjects
            ORDER BY department, semester, subject_name
        """)
        subjects = cursor.fetchall()
    except Exception:
        app.logger.exception("Quiz generator subject list could not be loaded")
        error_message = "Subjects are temporarily unavailable. Please try again."
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    return render_template(
        "quiz_generator.html",
        subjects=subjects,
        ai_configured=bool(app.config["AI_API_KEY"]),
        error_message=error_message
    )
@app.route("/student/quizzes")
def student_quizzes():

    if session.get("role") != "student":
        return redirect(url_for("home"))

    connection = None
    cursor = None
    subjects = []
    error_message = ""

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # Identify the logged-in student
        cursor.execute("""
            SELECT s.department, s.semester
            FROM users u
            JOIN students s ON u.student_id = s.student_id
            WHERE u.id = %s
              AND u.role = 'student'
        """, (session["user_id"],))

        student = cursor.fetchone()

        if not student:
            return "Student account not found.", 404

        # Load only this student's subjects
        cursor.execute("""
            SELECT
                subject_id,
                subject_code,
                subject_name,
                department,
                semester
            FROM subjects
            WHERE department = %s
              AND semester = %s
            ORDER BY subject_name
        """, (student["department"], student["semester"]))

        subjects = cursor.fetchall()

    except Exception:
        app.logger.exception("Student quiz page loading failed")
        error_message = "Subjects are temporarily unavailable."

    finally:
        if cursor is not None:
            cursor.close()

        if connection is not None:
            connection.close()

    return render_template(
        "quiz_generator.html",
        subjects=subjects,
        ai_configured=bool(app.config["AI_API_KEY"]),
        error_message=error_message
    )


@app.route("/api/quiz/generate", methods=["POST"])
def generate_quiz():
    if request.content_length is not None and request.content_length > 8192:
        return jsonify(error="The quiz request is too large."), 413

    body = request.get_json(silent=True)

    if not isinstance(body, dict):
        return jsonify(error="Send a valid JSON request."), 400

    subject_id = body.get("subject_id")

    if (
        isinstance(subject_id, bool)
        or not isinstance(subject_id, int)
        or subject_id < 1
    ):
        return jsonify(error="Choose a valid registered subject."), 400

    topic = body.get("topic", "")

    if not isinstance(topic, str) or len(topic) > 120:
        return jsonify(error="Topic must be 120 characters or fewer."), 400

    topic = topic.strip()

    difficulty = body.get("difficulty", "medium")

    if difficulty not in {"easy", "medium", "hard"}:
        return jsonify(error="Choose an available difficulty level."), 400

    question_count = body.get("question_count", 5)

    if (
        isinstance(question_count, bool)
        or not isinstance(question_count, int)
        or question_count not in range(3, 16)
    ):
        return jsonify(error="Choose between 3 and 15 questions."), 400

    connection = None
    cursor = None

    
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # Confirm the selected subject exists.
        cursor.execute(
            """
            SELECT subject_name, department, semester
            FROM subjects
            WHERE subject_id = %s
            """,
            (subject_id,)
        )
        subject = cursor.fetchone()

        if subject is None:
            return jsonify(
                error="Choose a subject that is registered in the app."
            ), 400

        # Restrict student quiz access
        if session.get("role") == "student":

            cursor.execute("""
                SELECT s.department, s.semester
                FROM users u
                JOIN students s ON u.student_id = s.student_id
                WHERE u.id = %s
                  AND u.role = 'student'
            """, (session["user_id"],))

            student = cursor.fetchone()

            if not student:
                return jsonify(
                    error="Student account not found."
                ), 403

            if (
                subject["department"] != student["department"]
                or subject["semester"] != student["semester"]
            ):
                return jsonify(
                    error="You are not authorized to access this subject's quiz."
                ), 403

        # Fetch matching questions from MySQL.
        sql = """
            SELECT
                question_text,
                option_a,
                option_b,
                option_c,
                option_d,
                correct_answer,
                explanation
            FROM quiz_questions
            WHERE subject_id = %s
              AND difficulty = %s
        """
        params = [subject_id, difficulty]

        if topic:
            sql += " AND topic LIKE %s"
            params.append("%" + topic + "%")

        sql += " ORDER BY RAND() LIMIT %s"
        params.append(question_count)

        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()

        # If the topic has no matches, try all topics at this difficulty.
        if not rows and topic:
            cursor.execute(
                """
                SELECT
                    question_text,
                    option_a,
                    option_b,
                    option_c,
                    option_d,
                    correct_answer,
                    explanation
                FROM quiz_questions
                WHERE subject_id = %s
                  AND difficulty = %s
                ORDER BY RAND()
                LIMIT %s
                """,
                (subject_id, difficulty, question_count)
            )
            rows = cursor.fetchall()

        if len(rows) < 3:
            return jsonify(
                error=(
                    "Not enough questions are available for this subject "
                    "and difficulty. Add at least 3 matching questions "
                    "to the question bank."
                )
            ), 400

        # Keep the response compatible with the existing quiz.js.
        questions = []

        for row in rows:
            questions.append({
    "question": row["question_text"],
    "prompt": row["question_text"],
    "options": [
        row["option_a"],
        row["option_b"],
        row["option_c"],
        row["option_d"]
    ],
    "correct_answer": int(row["correct_answer"]),
    "explanation": row["explanation"] or ""
})

        return jsonify(
            subject=subject["subject_name"],
            difficulty=difficulty,
            questions=questions
        )

    except Exception:
        app.logger.exception("Database quiz generation failed")
        return jsonify(
            error="Unable to generate the quiz from the question bank."
        ), 500

    finally:
        if cursor is not None:
            cursor.close()

        if connection is not None:
            connection.close()


@app.route("/export_performance")
def export_performance():
    import csv
    import io
    from flask import make_response

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                s.name,
                s.roll_number,
                m.marks_percentage,
                a.attendance_percentage
            FROM students s
            LEFT JOIN (
                SELECT
                    student_id,
                    AVG(
                        (internal_marks / NULLIF(max_marks, 0)) * 100
                    ) AS marks_percentage
                FROM marks
                GROUP BY student_id
            ) m ON s.student_id = m.student_id
            LEFT JOIN (
                SELECT
                    student_id,
                    (SUM(attended_classes) /
                     NULLIF(SUM(total_classes), 0)) * 100
                     AS attendance_percentage
                FROM attendance
                GROUP BY student_id
            ) a ON s.student_id = a.student_id
            ORDER BY s.name
        """)

        records = cursor.fetchall()

        output = io.StringIO()
        writer = csv.writer(output)

        writer.writerow([
            "Student Name",
            "Roll Number",
            "Marks Percentage",
            "Attendance Percentage",
            "Performance Category"
        ])

        for record in records:
            marks_pct = record["marks_percentage"]
            attendance_pct = record["attendance_percentage"]

            if marks_pct is None or attendance_pct is None:
                result = "Insufficient Data"
            elif marks_pct < 40 or attendance_pct < 75:
                result = "Needs Academic Support"
            elif marks_pct >= 75 and attendance_pct >= 85:
                result = "Strong Performance"
            else:
                result = "Satisfactory Performance"

            writer.writerow([
                record["name"],
                record["roll_number"],
                round(float(marks_pct), 2)
                if marks_pct is not None else "N/A",
                round(float(attendance_pct), 2)
                if attendance_pct is not None else "N/A",
                result
            ])

        response = make_response("\ufeff" + output.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = (
            "attachment; filename=student_performance.csv"
        )

        return response

    except Exception as e:
        print("CSV export error:", e)
        return "Unable to export the performance report. Check the terminal.", 500

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()
@app.route("/parent_notifications")
def parent_notifications():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                pn.notification_id,
                pn.student_id,
                s.name AS student_name,
                s.roll_number,
                pn.alert_type,
                pn.subject,
                pn.message,
                pn.email_status,
                pn.sms_status,
                pn.sent_at
            FROM parent_notifications pn
            JOIN students s
                ON pn.student_id = s.student_id
            ORDER BY pn.sent_at DESC
        """)

        notifications = cursor.fetchall()

        return render_template(
            "parent_notifications.html",
            notifications=notifications
        )

    except Exception:
        app.logger.exception("Parent notification history failed")
        return "Could not load notification history.", 500

    finally:
        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()
@app.route(
    "/notes-generator",
    methods=["GET", "POST"],
    endpoint="notes_generator_page"
)
def notes_generator():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        topic = request.form.get("topic", "").strip()
        notes_format = request.form.get("notes_format", "Detailed Notes")

        if not subject or not topic:
            flash("Please enter a subject and topic.", "error")
            return redirect(url_for("notes_generator_page"))

        generated_content = generate_notes(
            subject, topic, notes_format
        )

        if generated_content.startswith("Unable to generate") or \
           generated_content.startswith("The AI usage limit") or \
           generated_content.startswith("Gemini API key"):
            flash(generated_content, "error")
            return redirect(url_for("notes_generator_page"))
        connection = get_db_connection()
        cursor = connection.cursor()

        try:
            query = """
                INSERT INTO generated_notes
                (user_id, subject_name, topic, notes_format, generated_content)
                VALUES (%s, %s, %s, %s, %s)
            """
            cursor.execute(
                query,
                (session["user_id"], subject, topic, notes_format, generated_content)
            )
            connection.commit()
            flash("Notes generated and saved successfully!", "success")

        except Exception as e:
            connection.rollback()
            print("Error saving notes:", e)
            flash("Notes were generated but could not be saved.", "error")

        finally:
            cursor.close()
            connection.close()

        return render_template(
            "notes_generator.html",
            subjects=get_subject_names(),
            generated_content=generated_content,
            selected_subject=subject,
            selected_topic=topic
        )

    return render_template(
        "notes_generator.html",
        subjects=get_subject_names(),
        generated_content=None
    )
    

if __name__ == "__main__":
    app.run(debug=True)
