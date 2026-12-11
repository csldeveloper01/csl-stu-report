from django.db import migrations


_CURRENT_USER_UUID = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"
_CURRENT_ROLE = "COALESCE(current_setting('app.current_role', true), '')"
_CURRENT_COLLEGE_UUID = "NULLIF(current_setting('app.current_college_id', true), '')::uuid"
_CURRENT_BATCH_UUID = "NULLIF(current_setting('app.current_batch_id', true), '')::uuid"
_CURRENT_STUDENT_UUID = "NULLIF(current_setting('app.current_student_id', true), '')::uuid"

_ADMIN_ROLES = f"({_CURRENT_ROLE} IN ('SUPERUSER', 'SYSTEM'))"
_AUTH_OR_ADMIN = f"({_CURRENT_ROLE} IN ('SUPERUSER', 'SYSTEM', 'AUTH_LOOKUP'))"


def _tutor_owns_batch(batch_expr: str) -> str:
    return (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM organisations_tutorbatchassignment tba "
        f"WHERE tba.batch_id = {batch_expr} AND tba.is_active = true "
        f"AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )


def _college_admin_owns_batch(batch_expr: str) -> str:
    return (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM organisations_batch b "
        f"WHERE b.id = {batch_expr} AND b.college_id = {_CURRENT_COLLEGE_UUID}))"
    )


def apply_updated_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    stmts = []

    # students_studentprofile
    sp_select = " OR ".join([
        _AUTH_OR_ADMIN,
        f"({_CURRENT_ROLE} = 'STUDENT' AND user_id = {_CURRENT_USER_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_studentprofile_select ON students_studentprofile;",
        f"CREATE POLICY csl_studentprofile_select ON students_studentprofile FOR SELECT USING ({sp_select});",
    ])

    # coding_codingsubmission & coding_dailycodingprogress
    for tbl, prefix in (
        ("coding_codingsubmission", "codingsubmission"),
        ("coding_dailycodingprogress", "dailycoding"),
    ):
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
            _tutor_owns_batch("batch_id"),
            _college_admin_owns_batch("batch_id"),
        ])
        stmts.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
        ])

    # courses_batchcourseassignment
    bca_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_batchcourse_select ON courses_batchcourseassignment;",
        f"CREATE POLICY csl_batchcourse_select ON courses_batchcourseassignment FOR SELECT USING ({bca_sel});",
    ])

    # courses_studenttopicprogress & courses_studentcoursecompletion
    tutor_via_assignment = (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM courses_batchcourseassignment bca "
        f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = bca.batch_id "
        f"WHERE bca.id = assignment_id AND tba.is_active = true "
        f"AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )
    college_via_assignment = (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM courses_batchcourseassignment bca "
        f"JOIN organisations_batch b ON b.id = bca.batch_id "
        f"WHERE bca.id = assignment_id AND b.college_id = {_CURRENT_COLLEGE_UUID}))"
    )
    for tbl, prefix in (
        ("courses_studenttopicprogress", "topicprogress"),
        ("courses_studentcoursecompletion", "coursecompletion"),
    ):
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
            tutor_via_assignment,
            college_via_assignment,
        ])
        stmts.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
        ])

    # courses_batchtopiccompletion
    btc_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_batchtopic_select ON courses_batchtopiccompletion;",
        f"CREATE POLICY csl_batchtopic_select ON courses_batchtopiccompletion FOR SELECT USING ({btc_sel});",
    ])

    # projects_projectbatchassignment & projects_projectassignment
    for tbl, prefix, stu_clause in (
        ("projects_projectbatchassignment", "projbatch", f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})"),
        ("projects_projectassignment", "projassign", f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})"),
    ):
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            stu_clause,
            _tutor_owns_batch("batch_id"),
            _college_admin_owns_batch("batch_id"),
        ])
        stmts.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
        ])

    # projects_projectsubmission
    ps_tutor = (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM projects_projectassignment pa "
        f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = pa.batch_id "
        f"WHERE pa.id = assignment_id AND tba.is_active = true "
        f"AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )
    ps_college = (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM projects_projectassignment pa "
        f"JOIN organisations_batch b ON b.id = pa.batch_id "
        f"WHERE pa.id = assignment_id AND b.college_id = {_CURRENT_COLLEGE_UUID}))"
    )
    ps_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND EXISTS (SELECT 1 FROM projects_projectassignment pa WHERE pa.id = assignment_id AND pa.student_id = {_CURRENT_STUDENT_UUID}))",
        ps_tutor,
        ps_college,
    ])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_projsub_select ON projects_projectsubmission;",
        f"CREATE POLICY csl_projsub_select ON projects_projectsubmission FOR SELECT USING ({ps_sel});",
    ])

    # coding_batchproblem, coding_studentproblemassignment, attendance_attendancesession, assessments_assessment
    for tbl, prefix, extra in (
        ("coding_batchproblem", "batchproblem", None),
        ("coding_studentproblemassignment", "studprob", f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})"),
        ("attendance_attendancesession", "attsess", f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})"),
        ("assessments_assessment", "assess", f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})"),
    ):
        parts = [_ADMIN_ROLES]
        if extra:
            parts.append(extra)
        parts.extend([_tutor_owns_batch("batch_id"), _college_admin_owns_batch("batch_id")])
        sel_expr = " OR ".join(parts)
        stmts.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
        ])

    # attendance_studentattendance
    sa_tutor = (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM attendance_attendancesession s "
        f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = s.batch_id "
        f"WHERE s.id = session_id AND tba.is_active = true AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )
    sa_college = (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM attendance_attendancesession s "
        f"JOIN organisations_batch b ON b.id = s.batch_id "
        f"WHERE s.id = session_id AND b.college_id = {_CURRENT_COLLEGE_UUID}))"
    )
    sa_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
        sa_tutor,
        sa_college,
    ])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_studatt_select ON attendance_studentattendance;",
        f"CREATE POLICY csl_studatt_select ON attendance_studentattendance FOR SELECT USING ({sa_sel});",
    ])

    # assessments_assessmentresult & assessments_assessmentresulthistory
    for tbl, prefix in (
        ("assessments_assessmentresult", "assessres"),
        ("assessments_assessmentresulthistory", "assesshist"),
    ):
        ar_tutor = (
            f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
            f"SELECT 1 FROM assessments_assessment a "
            f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = a.batch_id "
            f"WHERE a.id = assessment_id AND tba.is_active = true AND tba.tutor_id = {_CURRENT_USER_UUID}))"
        )
        ar_college = (
            f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
            f"SELECT 1 FROM assessments_assessment a "
            f"JOIN organisations_batch b ON b.id = a.batch_id "
            f"WHERE a.id = assessment_id AND b.college_id = {_CURRENT_COLLEGE_UUID}))"
        )
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
            ar_tutor,
            ar_college,
        ])
        stmts.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
        ])

    with schema_editor.connection.cursor() as cursor:
        for stmt in stmts:
            cursor.execute(stmt)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0007_postgresql_rls_new_tables"),
        ("organisations", "0005_batch_multi_department"),
    ]

    operations = [
        migrations.RunPython(apply_updated_rls, migrations.RunPython.noop),
    ]
