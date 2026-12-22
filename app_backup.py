from datetime import date
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import (
    Flask, jsonify, render_template, request,
    redirect, url_for, session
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


def _build_timetable(subjects, days, periods_per_day, sessions_per_subject):
    total_sessions = len(subjects) * sessions_per_subject
    if sessions_per_subject > len(days):
        raise ValueError(
            "Classes per subject cannot exceed the number of teaching days "
            "when a subject is scheduled at most once per day."
        )
    if total_sessions > len(days) * periods_per_day:
        raise ValueError(
            "There are not enough weekly periods for this number of subjects "
            "and classes per subject."
        )

    timetable = [
        {
            "day": day,
            "slots": [None] * periods_per_day
        }
        for day in days
    ]
    day_loads = [0] * len(days)
    period_loads = [0] * periods_per_day
    subject_days = {subject["subject_id"]: set() for subject in subjects}

    faculty_loads = {}
    for subject in subjects:
        faculty_id = subject["faculty_id"]
        if faculty_id is not None:
            faculty_loads[faculty_id] = faculty_loads.get(faculty_id, 0) + 1

    ordered_subjects = sorted(
        subjects,
        key=lambda subject: (
            -faculty_loads.get(subject["faculty_id"], 0),
            str(subject["subject_name"]).casefold(),
            subject["subject_id"]
        )
    )

    for subject in ordered_subjects:
        for _ in range(sessions_per_subject):
            available = [
                (day_index, period_index)
                for day_index in range(len(days))
                if day_index not in subject_days[subject["subject_id"]]
                for period_index in range(periods_per_day)
                if timetable[day_index]["slots"][period_index] is None
            ]
            if not available:
                raise ValueError(
                    "A conflict-free timetable could not be generated with "
                    "these settings. Try adding teaching days or periods, "
                    "or reducing classes per subject."
                )

            day_index, period_index = min(
                available,
                key=lambda slot: (
                    day_loads[slot[0]],
                    period_loads[slot[1]],
                    abs(slot[1] - (periods_per_day - 1) / 2),
                    slot[0],
                    slot[1]
                )
            )
            timetable[day_index]["slots"][period_index] = subject
            subject_days[subject["subject_id"]].add(day_index)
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

@app.route("/")
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM students")
        student_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM faculty")
        faculty_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM subjects")
        subject_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM attendance")
        attendance_count = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM marks")
        marks_count = cursor.fetchone()[0]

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
        return render_template(
            "dashboard.html",
            user_name=session.get("user_name", "Faculty"),
            student_count=student_count,
            faculty_count=faculty_count,
            subject_count=subject_count,
            attendance_count=attendance_count,
            marks_count=marks_count,
            support_count=support_count,
            today_label=date.today().strftime("%A, %d %B %Y")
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
        form_values = {
            "name": name,
            "roll_number": roll_number,
            "email": email or "",
            "department": department,
            "semester": semester
        }

        if not name or not roll_number or not department or not semester:
            message = "Please fill in all required fields."
            error = True
        else:
            conn = None
            cursor = None

            try:
                conn = get_db_connection()
                cursor = conn.cursor()

                cursor.execute(
                    """
                    INSERT INTO students
                        (name, roll_number, email, department, semester)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (name, roll_number, email, department, int(semester))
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
            SELECT student_id, name, roll_number, email, department, semester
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

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))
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
        cursor = connection.cursor(dictionary=True)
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
            generated_timetable = _build_timetable(
                subject_records,
                days,
                periods_per_day,
                sessions_per_subject
            )
            message = (
                f"Generated a timetable for {len(subject_records)} subjects "
                f"across {days_count} days."
            )

    except ValueError as exc:
        message = str(exc)
        error = True
    except Exception:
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
    if request.content_length is not None and request.content_length > 32_768:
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
        return jsonify(error="Messages must be 2,000 characters or fewer."), 400

    history = body.get("history", [])
    if not isinstance(history, list) or len(history) > 10:
        return jsonify(
            error="Conversation history is invalid. Start a new chat."
        ), 400

    for item in history:
        if (
            not isinstance(item, dict)
            or item.get("role") not in {"user", "assistant"}
            or not isinstance(item.get("content"), str)
            or not item["content"].strip()
            or len(item["content"]) > 2000
        ):
            return jsonify(
                error="Conversation history is invalid. Start a new chat."
            ), 400

    text = message.strip().lower()

    if any(word in text for word in ["hello", "hi", "hey"]):
        answer = (
            "Hello! Welcome to Smart Faculty Assistant. "
            "I can help with academic management, attendance, marks, "
            "lesson planning, and project features."
        )

    elif "attendance" in text:
        answer = (
            "Attendance Management helps faculty record and review "
            "student attendance. Open the Attendance module in your "
            "Smart Faculty Assistant to manage attendance records."
        )

    elif "marks" in text or "result" in text or "exam" in text:
        answer = (
            "Marks Management helps faculty record student marks. "
            "Use the Marks module to enter marks and the Performance "
            "Prediction module to review available student performance data."
        )

    elif "student" in text:
        answer = (
            "The Student Management module helps you maintain student "
            "details. Open the Students section to manage student records."
        )

    elif "timetable" in text or "schedule" in text:
        answer = (
            "The Timetable module is intended to help organize class "
            "schedules. Open the Timetable section to explore its current "
            "features."
        )

    elif "note" in text or "study material" in text:
        answer = (
            "For study notes, specify the subject and topic you need. "
            "This basic chatbot does not generate new AI notes yet."
        )

    elif "assignment" in text:
        answer = (
            "The Assignment module is intended to support assignment "
            "management. Check the features currently available in your app."
        )

    elif "help" in text or "what can you do" in text:
        answer = (
            "I can answer basic questions about students, attendance, "
            "marks, timetables, assignments, and academic planning. "
            "My answers are predefined, so I cannot answer every question."
        )

    elif "thank" in text:
        answer = "You're welcome! I'm happy to help with your academic work."

    else:
        answer = (
            "I'm the basic Smart Faculty Assistant chatbot. I don't know "
            "the answer to that question yet. Try asking about students, "
            "attendance, marks, timetables, assignments, or help."
        )

    return jsonify(answer=answer)

@app.route("/quiz-generator")
def quiz_generator():
    connection = None
    cursor = None
    subjects = []
    error_message = ""

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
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


@app.route("/api/quiz/generate", methods=["POST"])
def generate_quiz():
    if not app.config["AI_API_KEY"]:
        return jsonify(
            error="AI is not configured. Add AI_API_KEY to your .env file and restart the app."
        ), 503

    if request.content_length is not None and request.content_length > 8192:
        return jsonify(error="The quiz request is too large."), 413
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Send a valid JSON request."), 400

    subject_id = body.get("subject_id")
    if isinstance(subject_id, bool) or not isinstance(subject_id, int) or subject_id < 1:
        return jsonify(error="Choose a valid registered subject."), 400

    topic = body.get("topic", "")
    if not isinstance(topic, str) or len(topic) > 120:
        return jsonify(error="Topic must be 120 characters or fewer."), 400
    topic = topic.strip()

    difficulty = body.get("difficulty", "medium")
    if (
        not isinstance(difficulty, str)
        or difficulty not in {"easy", "medium", "hard"}
    ):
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
        cursor.execute(
            """
            SELECT subject_code, subject_name, department, semester
            FROM subjects
            WHERE subject_id = %s
            """,
            (subject_id,)
        )
        subject = cursor.fetchone()
    except Exception:
        app.logger.exception("Quiz generator subject lookup failed")
        return jsonify(error="The selected subject is unavailable. Please try again."), 500
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()

    if subject is None:
        return jsonify(error="Choose a subject that is registered in the app."), 400

    subject_context = {
        "subject": subject["subject_name"],
        "subject_code": subject["subject_code"],
        "department": subject["department"],
        "semester": subject["semester"],
        "topic": topic or "the selected subject's core concepts",
        "difficulty": difficulty,
        "question_count": question_count
    }
    prompt = (
        "Create an accurate educational multiple-choice quiz using this context: "
        f"{json.dumps(subject_context, ensure_ascii=True, default=str)}. "
        "Return only a JSON object with a questions array. The array must contain "
        f"exactly {question_count} questions. Each question must have: question "
        "(string), options (an array of exactly four distinct answer strings), "
        "correct_answer (zero-based integer index into options), and explanation "
        "(a concise string explaining the answer). Use clear, age-appropriate "
        "academic language. Avoid duplicate questions and ensure exactly one "
        "correct option per question."
    )
    provider_request = Request(
        app.config["AI_API_URL"],
        data=json.dumps({
            "model": app.config["AI_MODEL"],
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You write accurate curriculum-aligned assessment "
                        "questions. Return valid JSON only; never include "
                        "markdown fences or extra commentary."
                    )
                },
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.5
        }).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {app.config['AI_API_KEY']}",
            "Content-Type": "application/json"
        },
        method="POST"
    )

    try:
        with urlopen(
            provider_request,
            timeout=app.config["AI_REQUEST_TIMEOUT"]
        ) as response:
            provider_body = response.read(1_000_001)
        if len(provider_body) > 1_000_000:
            return jsonify(error="The AI provider returned an oversized response."), 502
        provider_result = json.loads(provider_body)
        content = provider_result["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("AI provider returned non-text quiz data")
        content = content.strip()
        if content.startswith("```"):
            content = content.split("\n", 1)[-1]
            if content.rstrip().endswith("```"):
                content = content.rstrip()[:-3].strip()
        quiz_data = json.loads(content)
        questions = _validate_quiz_result(quiz_data, question_count)
    except HTTPError as exc:
        app.logger.error("Quiz AI provider returned HTTP status %s", exc.code)
        try:
            provider_error = json.loads(exc.read(16_384))
            provider_error = provider_error.get("error", {})
            provider_error_code = (
                provider_error.get("code")
                or provider_error.get("type")
                if isinstance(provider_error, dict)
                else None
            )
        except (OSError, ValueError, json.JSONDecodeError):
            provider_error_code = None

        if exc.code == 401:
            error_message = (
                "The AI provider rejected the API key. Check that AI_API_KEY in "
                ".env is correct and belongs to the configured provider."
            )
        elif exc.code == 403:
            error_message = (
                "The API key does not have permission to use this model or API. "
                "Check your provider project access."
            )
        elif exc.code == 429 and provider_error_code in {
            "insufficient_quota",
            "billing_hard_limit_reached",
            "quota_exceeded"
        }:
            error_message = (
                "The AI provider account has no available API quota. Check its "
                "billing setup and usage limits."
            )
        elif exc.code == 429:
            error_message = (
                "The AI provider rate limit was reached. Wait a little and try again."
            )
        elif exc.code == 404:
            error_message = (
                "The configured AI model or API endpoint was not found. Check "
                "AI_MODEL and AI_API_URL in .env."
            )
        elif exc.code == 400:
            error_message = (
                "The AI provider rejected the request. Check that AI_MODEL and "
                "AI_API_URL match your provider."
            )
        else:
            error_message = (
                "The AI provider could not generate the quiz. Check its API "
                "configuration and try again."
            )
        return jsonify(
            error=error_message
        ), 502
    except (URLError, TimeoutError, OSError):
        app.logger.exception("Quiz AI provider request failed")
        return jsonify(error="The AI service is unreachable. Please try again."), 502
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
        app.logger.exception("Quiz AI provider returned invalid quiz data")
        return jsonify(
            error="The AI provider returned an invalid quiz. Please generate it again."
        ), 502

    return jsonify(
        subject=subject["subject_name"],
        difficulty=difficulty,
        questions=questions
    )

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

if __name__ == "__main__":
    app.run(debug=True)
