@app.route("/pyq-hub")
@login_required
def pyq_hub():
    db = get_db()
    role = current_role()
    student_course_id = session.get("course_id")
    student_semester = session.get("semester")
    is_scoped_student = (
        role == "student" and bool(student_course_id) and bool(student_semester)
    )

    q = (request.args.get("q") or "").strip()
    course_filter = (request.args.get("course_id") or "").strip()
    semester_filter = (request.args.get("semester") or "").strip()
    subject_id = (request.args.get("subject_id") or "").strip()
    res_type = (request.args.get("type") or "").strip()
    year = (request.args.get("year") or "").strip()

    courses = db.execute("SELECT * FROM courses ORDER BY code ASC").fetchall()

    if is_scoped_student:
        subjects = db.execute(
            """
            SELECT s.*, c.code AS course_code, c.name AS course_name
            FROM subjects s
            JOIN courses c ON s.course_id = c.id
            WHERE s.course_id = ? AND s.semester = ?
            ORDER BY s.name ASC
            """,
            (student_course_id, student_semester),
        ).fetchall()
    else:
        subj_sql = """
            SELECT s.*, c.code AS course_code, c.name AS course_name
            FROM subjects s
            JOIN courses c ON s.course_id = c.id
            WHERE 1=1
        """
        subj_params = []
        if course_filter.isdigit():
            subj_sql += " AND s.course_id = ?"
            subj_params.append(int(course_filter))
        if semester_filter in SEMESTER_OPTIONS:
            subj_sql += " AND s.semester = ?"
            subj_params.append(semester_filter)
        subj_sql += " ORDER BY c.code ASC, s.semester ASC, s.name ASC"
        subjects = db.execute(subj_sql, subj_params).fetchall()

    years_rows = db.execute(
        "SELECT DISTINCT year FROM resources WHERE year IS NOT NULL ORDER BY year DESC"
    ).fetchall()
    years = [row["year"] for row in years_rows]

    query = """
        SELECT
            r.*,
            s.name AS subject_name,
            s.code AS subject_code,
            s.semester AS subject_semester,
            s.course_id AS subject_course_id,
            c.code AS course_code,
            c.name AS course_name
        FROM resources r
        JOIN subjects s ON r.subject_id = s.id
        JOIN courses c ON s.course_id = c.id
        WHERE 1=1
    """
    params = []

    if is_scoped_student:
        query += " AND s.course_id = ? AND s.semester = ?"
        params.extend([student_course_id, student_semester])
    else:
        if course_filter.isdigit():
            query += " AND s.course_id = ?"
            params.append(int(course_filter))
        if semester_filter in SEMESTER_OPTIONS:
            query += " AND s.semester = ?"
            params.append(semester_filter)

    if q:
        like_q = f"%{q}%"
        query += """
            AND (
                r.title LIKE ?
                OR r.description LIKE ?
                OR r.original_filename LIKE ?
                OR s.name LIKE ?
                OR s.code LIKE ?
                OR c.code LIKE ?
            )
        """
        params.extend([like_q, like_q, like_q, like_q, like_q, like_q])

    if subject_id.isdigit():
        query += " AND r.subject_id = ?"
        params.append(int(subject_id))

    if res_type in ("Notes", "PYQ"):
        query += " AND r.resource_type = ?"
        params.append(res_type)

    if year.isdigit():
        query += " AND r.year = ?"
        params.append(int(year))

    query += " ORDER BY r.created_at DESC, r.id DESC"
    resources = db.execute(query, params).fetchall()

    return render_template(
        "pyq_hub.html",
        resources=resources,
        subjects=subjects,
        courses=courses,
        years=years,
        is_scoped_student=is_scoped_student,
        filters={
            "q": q,
            "course_id": course_filter,
            "semester": semester_filter,
            "subject_id": subject_id,
            "type": res_type,
            "year": year,
        },
    )
