from db_config import get_db_connection


def get_academic_statistics():
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        statistics = {}

        # Total students
        cursor.execute("SELECT COUNT(*) AS total FROM students")
        statistics["total_students"] = cursor.fetchone()["total"]

        # Total faculty
        cursor.execute("SELECT COUNT(*) AS total FROM faculty")
        statistics["total_faculty"] = cursor.fetchone()["total"]

        # Total subjects
        cursor.execute("SELECT COUNT(*) AS total FROM subjects")
        statistics["total_subjects"] = cursor.fetchone()["total"]

        # Average attendance percentage
        cursor.execute("""
            SELECT ROUND(
                AVG(attended_classes * 100.0 /
                    NULLIF(total_classes, 0)), 2
            ) AS average_attendance
            FROM attendance
        """)
        result = cursor.fetchone()
        statistics["average_attendance"] = (
            result["average_attendance"] or 0
        )

        # Average marks percentage
        cursor.execute("""
            SELECT ROUND(
                AVG(internal_marks * 100.0 /
                    NULLIF(max_marks, 0)), 2
            ) AS average_marks
            FROM marks
        """)
        result = cursor.fetchone()
        statistics["average_marks"] = result["average_marks"] or 0
                # Parent notification statistics
        cursor.execute("""
            SELECT
                COUNT(*) AS total_notifications,

                SUM(CASE
                    WHEN LOWER(COALESCE(email_status, 'pending'))
                    IN ('sent', 'success', 'sent successfully')
                    THEN 1 ELSE 0
                END) AS emails_sent,

                SUM(CASE
                    WHEN LOWER(COALESCE(email_status, 'pending'))
                    NOT IN ('sent', 'success', 'sent successfully')
                    THEN 1 ELSE 0
                END) AS emails_pending

            FROM parent_notifications
        """)

        notification_stats = cursor.fetchone()

        statistics["total_notifications"] = (
            notification_stats["total_notifications"] or 0
        )

        statistics["emails_sent"] = (
            notification_stats["emails_sent"] or 0
        )

        statistics["emails_pending"] = (
            notification_stats["emails_pending"] or 0
        )
        return statistics

    except Exception as e:
        print("Database statistics error:", str(e))
        return None

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()

def answer_database_question(message):
    text = message.lower().strip()

    # Keywords for database questions
    student_words = ["student", "students", "student strength"]
    faculty_words = ["faculty", "faculties", "teacher", "teachers"]
    subject_words = ["subject", "subjects"]

    notification_words = [
        "notification", "notifications",
        "parent email", "parent emails",
        "email delivery", "email status"
    ]

    attendance_words = ["attendance", "attended"]

    marks_words = [
        "marks", "mark", "score", "scores",
        "academic performance", "student performance",
        "performing academically"
    ]

    summary_keywords = [
        "overall academic status",
        "overall academic summary",
        "overall summary",
        "complete dashboard",
        "dashboard statistics",
        "college data",
        "full summary"
    ]
    recommendation_keywords = [
        "recommendation",
        "recommendations",
        "suggest improvement",
        "suggest improvements",
        "need academic improvement",
        "academic support",
        "performance improvement"
    ]
    # Check whether the question relates to database information
    all_keywords = (
        student_words + faculty_words + subject_words
        + notification_words + attendance_words + marks_words
        + summary_keywords + recommendation_keywords
    )
    if not any(word in text for word in all_keywords):
        return None

    # Retrieve statistics from MySQL
    statistics = get_academic_statistics()

    if not statistics:
        return "Unable to retrieve academic statistics right now."

    # Overall academic summary
    if any(word in text for word in summary_keywords):
        return (
            "**Overall Academic Summary**\n\n"
            f"- Students: **{statistics['total_students']}**\n"
            f"- Faculty: **{statistics['total_faculty']}**\n"
            f"- Subjects: **{statistics['total_subjects']}**\n"
            f"- Average attendance: **{statistics['average_attendance']}%**\n"
            f"- Average marks: **{statistics['average_marks']}%**\n"
            f"- Parent notifications: **{statistics['total_notifications']}**\n"
            f"- Emails sent: **{statistics['emails_sent']}**\n"
            f"- Emails pending: **{statistics['emails_pending']}**"
        )
    
    # Student performance recommendations
    if any(word in text for word in recommendation_keywords):
        records = get_student_performance_summary()

        if records is None:
            return "Unable to retrieve student performance information."

        recommendations = []

        for student in records:
            attendance = student["attendance_percentage"]
            marks = student["marks_percentage"]

            if attendance is None and marks is None:
                continue

            issues = []

            if attendance is not None and attendance < 75:
                issues.append("Low attendance")

            if marks is not None and marks < 40:
                issues.append("Low marks")

            if issues:
                recommendations.append(
                    f"- **{student['name']}** "
                    f"({student['roll_number']})\n"
                    f"  - Attendance: "
                    f"{attendance if attendance is not None else 'No data'}%\n"
                    f"  - Marks: "
                    f"{marks if marks is not None else 'No data'}%\n"
                    f"  - Concern: {', '.join(issues)}\n"
                    f"  - Recommendation: "
                    f"Provide individual mentoring, academic support "
                    f"and follow-up."
                )

        if not recommendations:
            return (
                "No students currently meet the low-attendance "
                "or low-marks criteria."
            )

        return (
            "**Student Performance Recommendations**\n\n"
            + "\n\n".join(recommendations)
        )
  
    import re

    # Identify student name or roll number in marks questions
    marks_patterns = [
        r"(?:what are|show|get|display)\s+(.+?)'s\s+(?:marks|scores)",
        r"(?:show|get|display)\s+(?:the\s+)?(?:marks|scores)\s+of\s+(.+)",
        r"(.+?)\s+(?:marks|scores)"
    ]

    # Identify student name or roll number in attendance questions
    attendance_patterns = [
        r"(?:show|get|display)\s+(.+?)'s\s+attendance",
        r"what is\s+(.+?)'s\s+attendance",
        r"attendance\s+of\s+(.+)"
    ]

    # Student marks search
    if any(word in text for word in ["marks", "mark", "scores", "score"]):
        student_identifier = None

        for pattern in marks_patterns:
            match = re.search(pattern, text)

            if match:
                student_identifier = match.group(1).strip().rstrip("?.!")
                break

        if student_identifier:
            records = get_student_marks(student_identifier)

            if records is None:
                return "Unable to retrieve student marks right now."

            if not records:
                return f"No marks found for '{student_identifier}'."

            result = "**Student Marks Details**\n\n"

            for record in records:
                result += (
                    f"- **Student:** {record['name']}\n"
                    f"- **Roll Number:** {record['roll_number']}\n"
                    f"- **Subject:** {record['subject']}\n"
                    f"- **Marks:** {record['internal_marks']}/"
                    f"{record['max_marks']}\n"
                    f"- **Exam:** {record['exam_type']}\n\n"
                )

            return result

    # Find students with low attendance
    if "attendance" in text and any(
        word in text for word in ["low", "below", "shortage", "shortage list"]
    ):
        import re

        match = re.search(r"(?:below|under)\s+(\d+(?:\.\d+)?)", text)
        threshold = float(match.group(1)) if match else 75

        records = get_low_attendance_students(threshold)

        if records is None:
            return "Unable to retrieve low-attendance records right now."

        if not records:
            return (
                f"No students have attendance below {threshold}%."
            )

        result = (
            f"**Students with Attendance Below {threshold}%**\n\n"
        )

        for record in records:
            result += (
                f"- **Name:** {record['name']}\n"
                f"- **Roll Number:** {record['roll_number']}\n"
                f"- **Department:** {record['department']}\n"
                f"- **Subject:** {record['subject']}\n"
                f"- **Attendance:** "
                f"{record['attendance_percentage']}%\n\n"
            )

        return result

    # Student attendance search
    if "attendance" in text:
        student_identifier = None

        for pattern in attendance_patterns:
            match = re.search(pattern, text)

            if match:
                student_identifier = match.group(1).strip().rstrip("?.!")
                break

        if student_identifier:
            records = get_student_attendance(student_identifier)

            if records is None:
                return "Unable to retrieve student attendance right now."

            if not records:
                return f"No attendance records found for '{student_identifier}'."

            result = "**Student Attendance Details**\n\n"

            for record in records:
                result += (
                    f"- **Student:** {record['name']}\n"
                    f"- **Roll Number:** {record['roll_number']}\n"
                    f"- **Subject:** {record['subject']}\n"
                    f"- **Attended:** {record['attended_classes']}/"
                    f"{record['total_classes']}\n"
                    f"- **Attendance:** "
                    f"{record['attendance_percentage']}%\n\n"
                )

            return result
# Find students with low marks
    if any(word in text for word in [
        "low marks", "low performance",
        "below", "scored below", "poor performance"
    ]):
        import re

        match = re.search(
            r"(?:below|under)\s+(\d+(?:\.\d+)?)",
            text
        )

        threshold = float(match.group(1)) if match else 40

        records = get_low_performance_students(threshold)

        if records is None:
            return "Unable to retrieve student performance records right now."

        if not records:
            return f"No students have marks below {threshold}%."

        result = (
            f"**Students with Marks Below {threshold}%**\n\n"
        )

        for record in records:
            result += (
                f"- **Name:** {record['name']}\n"
                f"- **Roll Number:** {record['roll_number']}\n"
                f"- **Department:** {record['department']}\n"
                f"- **Subject:** {record['subject']}\n"
                f"- **Marks:** {record['marks_percentage']}%\n\n"
            )

        return result

# Search for individual student details
    import re

    search_patterns = [
        r"(?:show|find|search)\s+(?:the\s+)?student\s+details\s+of\s+(.+)",
        r"(?:show|find|search)\s+details\s+of\s+(?:the\s+)?student\s+(.+)",
        r"(?:show|find|search)\s+(?:the\s+)?student\s+(.+)",
        r"what are the details of\s+(?:the\s+)?student\s+(.+)"
    ]
    student_name = None

    for pattern in search_patterns:
        match = re.search(pattern, text)

        if match:
            student_name = match.group(1).strip().rstrip("?.!")
            break

    if student_name:
        students = search_student_details(student_name)

        if students is None:
            return "Unable to search student records right now."

        if not students:
            return f"No student found with the name or roll number '{student_name}'."

        result = "**Student Details**\n\n"

        for student in students:
            result += (
                f"- **Name:** {student['name']}\n"
                f"- **Roll Number:** {student['roll_number']}\n"
                f"- **Department:** {student['department']}\n"
                f"- **Semester:** {student['semester']}\n"
                f"- **Email:** {student['email']}\n\n"
            )

        return result

    # Student count
    if any(word in text for word in student_words):
        return (
            f"There are currently **{statistics['total_students']}** "
            "students registered."
        )

    # Faculty count
    if any(word in text for word in faculty_words):
        return (
            f"There are currently **{statistics['total_faculty']}** "
            "faculty members registered."
        )

    
    # Subject count
    if any(word in text for word in subject_words):
        return (
            f"There are currently **{statistics['total_subjects']}** "
            "subjects registered."
        )

    # Parent notification statistics
    if any(word in text for word in notification_words):
        if "pending" in text:
            return (
                f"There are **{statistics['emails_pending']}** "
                "parent notification emails pending."
            )

        if any(word in text for word in ["sent", "delivered", "successful"]):
            return (
                f"**{statistics['emails_sent']}** parent notification "
                "emails have been sent successfully."
            )

        return (
            f"There are **{statistics['total_notifications']}** "
            "parent notifications recorded. "
            f"Emails sent: **{statistics['emails_sent']}**. "
            f"Emails pending: **{statistics['emails_pending']}**."
        )

    # Attendance percentage
    if any(word in text for word in attendance_words):
        return (
            f"The average attendance is "
            f"**{statistics['average_attendance']}%**."
        )

    
    # Marks and academic performance
    if any(word in text for word in marks_words):
        return (
            f"The average marks percentage is "
            f"**{statistics['average_marks']}%**."
        )

    return None

def search_student_details(student_name):
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        search_value = f"%{student_name}%"

        query = """
            SELECT
                student_id,
                name,
                roll_number,
                department,
                semester,
                email
            FROM students
            WHERE name LIKE %s OR roll_number LIKE %s
        """

        cursor.execute(query, (search_value, search_value))
        students = cursor.fetchall()

        return students

    except Exception as e:
        print("Student search error:", str(e))
        return None

    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

def get_student_marks(student_identifier):
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        search_value = f"%{student_identifier}%"

        query = """
            SELECT
                s.name,
                s.roll_number,
                m.subject,
                m.internal_marks,
                m.max_marks,
                m.exam_type,
                m.exam_date
            FROM marks m
            JOIN students s ON m.student_id = s.student_id
            WHERE s.name LIKE %s OR s.roll_number LIKE %s
            ORDER BY m.exam_date DESC
        """

        cursor.execute(query, (search_value, search_value))
        return cursor.fetchall()

    except Exception as e:
        print("Student marks error:", str(e))
        return None

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

def get_student_attendance(student_identifier):
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        search_value = f"%{student_identifier}%"

        query = """
            SELECT
                s.name,
                s.roll_number,
                a.subject,
                a.total_classes,
                a.attended_classes,
                ROUND(
                    a.attended_classes * 100.0 /
                    NULLIF(a.total_classes, 0), 2
                ) AS attendance_percentage
            FROM attendance a
            JOIN students s ON a.student_id = s.student_id
            WHERE s.name LIKE %s OR s.roll_number LIKE %s
        """

        cursor.execute(query, (search_value, search_value))
        return cursor.fetchall()

    except Exception as e:
        print("Student attendance error:", str(e))
        return None

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

def get_low_attendance_students(threshold=75):
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        query = """
            SELECT
                s.name,
                s.roll_number,
                s.department,
                a.subject,
                SUM(a.attended_classes) AS attended_classes,
                SUM(a.total_classes) AS total_classes,
                ROUND(
                    SUM(a.attended_classes) * 100.0 /
                    NULLIF(SUM(a.total_classes), 0), 2
                ) AS attendance_percentage
            FROM students s
            JOIN attendance a ON s.student_id = a.student_id
            GROUP BY
                s.student_id,
                s.name,
                s.roll_number,
                s.department,
                a.subject
            HAVING attendance_percentage < %s
            ORDER BY attendance_percentage ASC
        """

        cursor.execute(query, (threshold,))
        return cursor.fetchall()

    except Exception as e:
        print("Low attendance search error:", str(e))
        return None

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

def get_low_performance_students(threshold=40):
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        query = """
            SELECT
                s.name,
                s.roll_number,
                s.department,
                m.subject,
                ROUND(
                    AVG(m.internal_marks * 100.0 /
                        NULLIF(m.max_marks, 0)), 2
                ) AS marks_percentage
            FROM students s
            JOIN marks m ON s.student_id = m.student_id
            GROUP BY
                s.student_id,
                s.name,
                s.roll_number,
                s.department,
                m.subject
            HAVING marks_percentage < %s
            ORDER BY marks_percentage ASC
        """

        cursor.execute(query, (threshold,))
        return cursor.fetchall()

    except Exception as e:
        print("Low performance search error:", str(e))
        return None

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

def get_student_performance_summary():
    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        query = """
            SELECT
                s.student_id,
                s.name,
                s.roll_number,
                s.department,

                attendance_data.attendance_percentage,
                marks_data.marks_percentage

            FROM students s

            LEFT JOIN (
                SELECT
                    student_id,
                    ROUND(
                        SUM(attended_classes) * 100.0 /
                        NULLIF(SUM(total_classes), 0), 2
                    ) AS attendance_percentage
                FROM attendance
                GROUP BY student_id
            ) attendance_data
                ON s.student_id = attendance_data.student_id

            LEFT JOIN (
                SELECT
                    student_id,
                    ROUND(
                        AVG(internal_marks * 100.0 /
                            NULLIF(max_marks, 0)), 2
                    ) AS marks_percentage
                FROM marks
                GROUP BY student_id
            ) marks_data
                ON s.student_id = marks_data.student_id

            ORDER BY s.name
        """

        cursor.execute(query)
        return cursor.fetchall()

    except Exception as e:
        print("Student performance summary error:", str(e))
        return None

    finally:
        if cursor:
            cursor.close()

        if connection and connection.is_connected():
            connection.close()
def save_chat_history(user_id, user_message, assistant_response):
    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        query = """
            INSERT INTO chat_history
            (user_id, user_message, assistant_response)
            VALUES (%s, %s, %s)
        """
        cursor.execute(
            query,
            (user_id, user_message, assistant_response)
        )
        connection.commit()
        return True

    except Exception:
        print("Error saving chat history:")
        import traceback
        traceback.print_exc()
        connection.rollback()
        return False

    finally:
        cursor.close()
        connection.close()
def get_chat_history(user_id):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        query = """
            SELECT id, user_message, assistant_response, created_at
            FROM chat_history
            WHERE user_id = %s
            ORDER BY created_at DESC
        """

        cursor.execute(query, (user_id,))
        history = cursor.fetchall()

        return history

    except Exception:
        print("Error retrieving chat history:")
        import traceback
        traceback.print_exc()
        return []

    finally:
        cursor.close()
        connection.close()  
def get_subject_names():
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        query = """
            SELECT DISTINCT subject_name
            FROM subjects
            ORDER BY subject_name
        """
        cursor.execute(query)
        subjects = cursor.fetchall()
        print("Subjects retrieved from database:", subjects)

        return [row["subject_name"] for row in subjects]

    except Exception as e:
        print("Error retrieving subjects:", e)
        return []

    finally:
        cursor.close()
        connection.close()     