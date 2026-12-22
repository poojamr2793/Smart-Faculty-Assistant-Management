from datetime import date

from db_config import get_db_connection


STUDENT_COUNT = 36
STUDENT_NAMES = (
    "Aarav Sharma",
    "Ananya Iyer",
    "Vivaan Patel",
    "Diya Nair",
    "Arjun Mehta",
    "Kavya Reddy",
    "Aditya Rao",
    "Meera Krishnan",
    "Ishaan Gupta",
    "Saanvi Desai",
    "Rohan Kulkarni",
    "Aditi Menon",
    "Karthik Subramanian",
    "Priya Joshi",
    "Neel Shah",
    "Anika Bose",
    "Rahul Verma",
    "Isha Choudhary",
    "Dev Malhotra",
    "Nandini Pillai",
    "Siddharth Bhat",
    "Tara Mukherjee",
    "Varun Kapoor",
    "Lakshmi Srinivasan",
    "Kabir Singh",
    "Sneha Patil",
    "Yash Tiwari",
    "Pooja Banerjee",
    "Aman Khanna",
    "Riya Chakraborty",
    "Harsh Venkatesh",
    "Nisha Sethi",
    "Mohan Das",
    "Aarya Shetty",
    "Sanjay Kulkarni",
    "Fatima Khan",
)
DEPARTMENTS = (
    ("Computer Science", "CS"),
    ("MCA", "MCA"),
    ("CSE", "CSE"),
)
SUBJECT_NAMES = {
    "Computer Science": ("Programming Foundations", "Software Studio"),
    "MCA": ("Applied Data Analysis", "Database Systems"),
    "CSE": ("Computer Networks", "Cloud Applications"),
}
EXAMS = (
    ("Internal 1", date(2026, 1, 15), -4),
    ("Assignment", date(2026, 2, 15), 1),
    ("Semester Exam", date(2026, 3, 15), 3),
)


def performance_profile(index: int) -> tuple[float, int]:
    if index < 6:
        return 25 + index * 2, 45 + index * 4
    if index < 12:
        offset = index - 6
        return 32 + offset, 82 + offset
    if index < 18:
        offset = index - 12
        return 54 + offset * 3, 55 + offset * 3
    if index < 24:
        offset = index - 18
        return 58 + offset * 3, 76 + offset
    offset = index - 24
    return 78 + offset * 1.5, min(97, 86 + offset)


def main() -> None:
    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute(
            "SELECT department, MIN(faculty_id) FROM faculty GROUP BY department"
        )
        faculty_by_department = dict(cursor.fetchall())
        missing_departments = {
            department
            for department, _ in DEPARTMENTS
            if department not in faculty_by_department
        }
        if missing_departments:
            raise RuntimeError(
                "Missing faculty departments required for demo subjects: "
                + ", ".join(sorted(missing_departments))
            )

        cursor.execute("SELECT id FROM users ORDER BY id LIMIT 1")
        user_row = cursor.fetchone()
        if user_row is None:
            raise RuntimeError("Create a login account before seeding demo data.")
        user_id = user_row[0]

        subject_definitions = []
        for department, department_code in DEPARTMENTS:
            for semester in (1, 3):
                for subject_index, subject_name in enumerate(
                    SUBJECT_NAMES[department], start=1
                ):
                    subject_definitions.append({
                        "code": f"DEMO-{department_code}-S{semester}-{subject_index:02d}",
                        "name": f"{subject_name} {semester}",
                        "department": department,
                        "semester": semester,
                        "faculty_id": faculty_by_department[department]
                    })

        for subject in subject_definitions:
            cursor.execute(
                "SELECT subject_id FROM subjects WHERE subject_code = %s",
                (subject["code"],)
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    """
                    INSERT INTO subjects
                        (subject_code, subject_name, department, semester, faculty_id)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        subject["code"], subject["name"], subject["department"],
                        subject["semester"], subject["faculty_id"]
                    )
                )

        subject_names_by_term = {}
        for subject in subject_definitions:
            key = (subject["department"], subject["semester"])
            subject_names_by_term.setdefault(key, []).append(subject["name"])

        added_students = 0
        renamed_students = 0
        added_attendance = 0
        added_marks = 0

        for index in range(STUDENT_COUNT):
            department, _ = DEPARTMENTS[index // 12]
            semester = 1 if index % 2 == 0 else 3
            roll_number = f"DEMO-2026-{index + 1:03d}"
            email = f"demo.student.{index + 1:03d}@example.test"
            name = STUDENT_NAMES[index]

            cursor.execute(
                "SELECT student_id FROM students WHERE roll_number = %s",
                (roll_number,)
            )
            student_row = cursor.fetchone()
            if student_row is None:
                cursor.execute(
                    """
                    INSERT INTO students
                        (name, roll_number, email, department, semester)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        name, roll_number, email,
                        department, semester
                    )
                )
                cursor.execute(
                    "SELECT student_id FROM students WHERE roll_number = %s",
                    (roll_number,)
                )
                student_row = cursor.fetchone()
                added_students += 1
            else:
                cursor.execute(
                    """
                    UPDATE students
                    SET name = %s
                    WHERE student_id = %s
                      AND roll_number = %s
                      AND name LIKE 'Demo Learner %'
                    """,
                    (name, student_row[0], roll_number)
                )
                renamed_students += cursor.rowcount
            student_id = student_row[0]

            marks_percentage, attendance_percentage = performance_profile(index)
            attended_classes = round(attendance_percentage / 5)
            term_subjects = subject_names_by_term[(department, semester)]

            for subject_name in term_subjects:
                cursor.execute(
                    """
                    SELECT attendance_id
                    FROM attendance
                    WHERE student_id = %s AND subject = %s
                    """,
                    (student_id, subject_name)
                )
                if cursor.fetchone() is None:
                    cursor.execute(
                        """
                        INSERT INTO attendance
                            (student_id, subject, total_classes, attended_classes, marked_by)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (student_id, subject_name, 20, attended_classes, user_id)
                    )
                    added_attendance += 1

            for exam_index, (exam_type, exam_date, offset) in enumerate(EXAMS):
                subject_name = term_subjects[exam_index % len(term_subjects)]
                cursor.execute(
                    """
                    SELECT mark_id
                    FROM marks
                    WHERE student_id = %s AND subject = %s
                      AND exam_type = %s AND exam_date = %s
                    """,
                    (student_id, subject_name, exam_type, exam_date)
                )
                if cursor.fetchone() is None:
                    cursor.execute(
                        """
                        INSERT INTO marks
                            (student_id, subject, internal_marks, exam_type,
                             max_marks, exam_date, entered_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            student_id, subject_name, marks_percentage + offset,
                            exam_type, 100, exam_date, user_id
                        )
                    )
                    added_marks += 1

        connection.commit()
        print("Demo data is ready.")
        print(f"Students added: {added_students}")
        print(f"Placeholder demo names updated: {renamed_students}")
        print(f"Attendance records added: {added_attendance}")
        print(f"Marks records added: {added_marks}")
        print(f"Demo subjects available: {len(subject_definitions)}")
        print("Run this script again safely; existing demo records are skipped.")

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    main()
