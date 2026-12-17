"""教学班管理测试：CRUD 校验、选课名单与 Excel 课表导入（含错误行报告）。"""

from io import BytesIO

from openpyxl import Workbook, load_workbook

from app.models.course_class import CourseClass, StudentCourseClass
from app.services import schedule_service

IMPORT_HEADERS = [
    "用户名",
    "课程代码",
    "课程名称",
    "任课教师",
    "星期",
    "开始节次",
    "结束节次",
    "起始周",
    "结束周",
    "地点",
]


def _xlsx_bytes(rows: list[list], headers: list[str] | None = None) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers or IMPORT_HEADERS)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def _import(client, headers, content: bytes, filename: str = "classes.xlsx"):
    return await client.post(
        "/api/course-classes/import",
        headers=headers,
        files={
            "file": (
                filename,
                content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )


# ---------------------------------------------------------------- 教学班 CRUD


async def test_admin_lists_classes_with_student_count(client, seeded):
    resp = await client.get("/api/course-classes", headers=seeded.admin_headers)
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert len(data) == 2
    first = data[0]
    assert first["course_name"] == "数据库原理"
    assert first["course_code"] == "CS101"
    assert first["teacher"] == "张老师"
    assert first["weekday"] == 2
    assert first["weekday_label"] == "周二"
    assert first["period"] == "第1-2节"
    assert first["week_range"] == "第1-20周"
    assert first["student_count"] == 1

    filtered = await client.get(
        "/api/course-classes",
        headers=seeded.admin_headers,
        params={"weekday": 3, "teacher": "李"},
    )
    assert [item["course_name"] for item in filtered.json()["data"]] == ["数据结构"]

    by_course = await client.get(
        "/api/course-classes",
        headers=seeded.admin_headers,
        params={"course_id": seeded.course_db.id},
    )
    assert len(by_course.json()["data"]) == 1


async def test_student_cannot_manage_classes(client, seeded):
    assert (
        await client.get("/api/course-classes", headers=seeded.aaa_headers)
    ).json()["code"] == 403
    created = await client.post(
        "/api/course-classes",
        headers=seeded.aaa_headers,
        json={
            "course_id": seeded.course_db.id,
            "teacher": "张老师",
            "weekday": 1,
            "start_period": 1,
            "end_period": 2,
            "start_week": 1,
            "end_week": 16,
            "location": "实验楼A301",
        },
    )
    assert created.json()["code"] == 403
    assert (
        await client.put(
            f"/api/course-classes/{seeded.class_a.id}/students",
            headers=seeded.aaa_headers,
            json={"user_ids": [seeded.stu_a.id]},
        )
    ).json()["code"] == 403
    assert (
        await client.get(
            "/api/course-classes/template", headers=seeded.aaa_headers
        )
    ).json()["code"] == 403


async def test_admin_creates_class(client, seeded):
    resp = await client.post(
        "/api/course-classes",
        headers=seeded.admin_headers,
        json={
            "course_id": seeded.course_ds.id,
            "teacher": " 王老师 ",
            "weekday": 5,
            "start_period": 5,
            "end_period": 6,
            "start_week": 1,
            "end_week": 16,
            "location": "信息楼D202",
        },
    )
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert data["course_name"] == "数据结构"
    assert data["teacher"] == "王老师"
    assert data["weekday_label"] == "周五"
    assert data["period"] == "第5-6节"
    assert data["week_range"] == "第1-16周"
    assert data["student_count"] == 0


async def test_create_class_validates_fields(client, seeded):
    base = {
        "course_id": seeded.course_ds.id,
        "teacher": "王老师",
        "weekday": 5,
        "start_period": 5,
        "end_period": 6,
        "start_week": 1,
        "end_week": 16,
        "location": "信息楼D202",
    }

    async def post(**overrides):
        payload = {**base, **overrides}
        return (
            await client.post(
                "/api/course-classes", headers=seeded.admin_headers, json=payload
            )
        ).json()

    assert (await post(teacher="  "))["message"] == "请输入任课教师"
    assert (await post(weekday=8))["message"] == "星期应为 1-7（周一到周日）"
    assert (await post(start_period=7, end_period=6))["message"] == "开始节次不能晚于结束节次"
    assert (await post(end_period=13))["message"] == "节次应在 1-12 之间"
    assert (await post(start_week=9, end_week=8))["message"] == "起始周不能晚于结束周"
    assert (await post(end_week=31))["message"] == "周次应在 1-30 之间"
    assert (await post(course_id=9999))["message"] == "课程不存在"
    assert (await post(location="x" * 101))["message"] == "上课地点不能超过100个字"

    duplicated = await post(
        course_id=seeded.course_db.id,
        teacher="张老师",
        weekday=2,
        start_period=1,
        end_period=2,
        start_week=1,
        end_week=20,
        location="实验楼A301",
    )
    assert duplicated["message"] == "相同的教学班已存在"


async def test_admin_updates_class(client, seeded):
    class_id = seeded.class_a.id
    updated = await client.put(
        f"/api/course-classes/{class_id}",
        headers=seeded.admin_headers,
        json={"location": "实验楼A302", "end_week": 18, "teacher": "赵老师"},
    )
    data = updated.json()["data"]
    assert data["location"] == "实验楼A302"
    assert data["week_range"] == "第1-18周"
    assert data["teacher"] == "赵老师"
    assert data["period"] == "第1-2节"

    cleared = await client.put(
        f"/api/course-classes/{class_id}",
        headers=seeded.admin_headers,
        json={"location": ""},
    )
    assert cleared.json()["data"]["location"] is None

    bad = await client.put(
        f"/api/course-classes/{class_id}",
        headers=seeded.admin_headers,
        json={"start_period": 5, "end_period": 4},
    )
    assert bad.json()["message"] == "开始节次不能晚于结束节次"

    # 改成与另一个教学班完全一致会被拦截
    duplicate = await client.put(
        f"/api/course-classes/{class_id}",
        headers=seeded.admin_headers,
        json={
            "course_id": seeded.course_ds.id,
            "teacher": "李老师",
            "weekday": 3,
            "start_period": 3,
            "end_period": 4,
            "start_week": 1,
            "end_week": 20,
            "location": "教学楼B205",
        },
    )
    assert duplicate.json()["message"] == "相同的教学班已存在"

    missing = await client.put(
        "/api/course-classes/9999",
        headers=seeded.admin_headers,
        json={"location": "x"},
    )
    assert missing.json()["message"] == "教学班不存在"


async def test_admin_deletes_class_and_enrollments(client, db, seeded):
    class_id = seeded.class_a.id
    resp = await client.delete(
        f"/api/course-classes/{class_id}", headers=seeded.admin_headers
    )
    assert resp.json()["code"] == 200
    db.expire_all()
    assert db.query(CourseClass).filter(CourseClass.id == class_id).count() == 0
    assert (
        db.query(StudentCourseClass)
        .filter(StudentCourseClass.class_id == class_id)
        .count()
        == 0
    )

    again = await client.delete(
        f"/api/course-classes/{class_id}", headers=seeded.admin_headers
    )
    assert again.json()["message"] == "教学班不存在"


# ---------------------------------------------------------------- 选课学生名单


async def test_class_students_list_and_replace(client, seeded):
    listed = await client.get(
        f"/api/course-classes/{seeded.class_a.id}/students",
        headers=seeded.admin_headers,
    )
    assert listed.json()["data"] == [
        {"id": seeded.stu_a.id, "username": "aaa", "name": "小白"}
    ]

    # 全量替换为小黑（重复 ID 自动去重）
    updated = await client.put(
        f"/api/course-classes/{seeded.class_a.id}/students",
        headers=seeded.admin_headers,
        json={"user_ids": [seeded.stu_b.id, seeded.stu_b.id]},
    )
    assert updated.json()["data"] == [
        {"id": seeded.stu_b.id, "username": "bbb", "name": "小黑"}
    ]
    # 清空名单
    cleared = await client.put(
        f"/api/course-classes/{seeded.class_a.id}/students",
        headers=seeded.admin_headers,
        json={"user_ids": []},
    )
    assert cleared.json()["data"] == []


async def test_set_students_validates_user_and_role(client, seeded):
    missing = await client.put(
        f"/api/course-classes/{seeded.class_a.id}/students",
        headers=seeded.admin_headers,
        json={"user_ids": [9999]},
    )
    assert missing.json()["message"] == "用户不存在：9999"

    admin_user = await client.put(
        f"/api/course-classes/{seeded.class_a.id}/students",
        headers=seeded.admin_headers,
        json={"user_ids": [seeded.admin.id]},
    )
    assert admin_user.json()["message"] == "只能将学生加入教学班"

    not_found = await client.get(
        "/api/course-classes/9999/students", headers=seeded.admin_headers
    )
    assert not_found.json()["message"] == "教学班不存在"


# ---------------------------------------------------------------- Excel 导入


async def test_import_creates_classes_and_enrollments(client, db, seeded):
    content = _xlsx_bytes(
        [
            ["aaa", "CS101", "数据库原理", "张老师", "周二", 1, 2, 1, 20, "实验楼A301"],
            ["aaa", "CS102", "数据结构", "李老师", 3, 3, 4, 1, 16, "教学楼B205"],
            ["bbb", "", "数据结构", "李老师", "周三", 3, 4, 1, 16, "教学楼B205"],
        ]
    )
    resp = await _import(client, seeded.admin_headers, content)
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert data["total_rows"] == 3
    assert data["success_rows"] == 3
    assert data["failed_rows"] == 0
    assert data["errors"] == []
    # 第一行命中已有的教学班且 aaa 已在其中，不新增选课；第二行新建一个教学班并为 aaa、bbb 选课
    assert data["created_classes"] == 1
    assert data["created_enrollments"] == 2

    db.expire_all()
    new_class = (
        db.query(CourseClass)
        .filter(
            CourseClass.course_id == seeded.course_ds.id,
            CourseClass.start_week == 1,
            CourseClass.end_week == 16,
        )
        .one()
    )
    enrolled = {
        row.user_id
        for row in db.query(StudentCourseClass)
        .filter(StudentCourseClass.class_id == new_class.id)
        .all()
    }
    assert enrolled == {seeded.stu_a.id, seeded.stu_b.id}
    # 第一行命中已有教学班，不重复建班
    assert (
        db.query(CourseClass)
        .filter(CourseClass.course_id == seeded.course_db.id)
        .count()
        == 1
    )

    # 重复导入同一份文件：不会重复建班和建选课关系
    again = await _import(client, seeded.admin_headers, content)
    assert again.json()["data"]["created_classes"] == 0
    assert again.json()["data"]["created_enrollments"] == 0
    assert again.json()["data"]["success_rows"] == 3


async def test_import_reports_error_rows_and_keeps_valid_rows(client, db, seeded):
    content = _xlsx_bytes(
        [
            ["aaa", "CS102", "数据结构", "李老师", "周三", 3, 4, 1, 16, "教学楼B205"],
            ["nobody", "CS102", "", "李老师", "周三", 3, 4, 1, 16, "教学楼B205"],
            ["admin", "CS102", "", "李老师", "周三", 3, 4, 1, 16, "教学楼B205"],
            ["bbb", "CS999", "", "李老师", "周三", 3, 4, 1, 16, ""],
            ["bbb", "CS101", "数据结构", "李老师", "周三", 3, 4, 1, 16, ""],
            ["bbb", "CS102", "", "李老师", "周八", 3, 4, 1, 16, ""],
            ["bbb", "CS102", "", "李老师", 8, 3, 4, 1, 16, ""],
            ["bbb", "CS102", "", "李老师", 3, 5, 4, 1, 16, ""],
            ["bbb", "CS102", "", "李老师", 3, 3, 4, 9, 8, ""],
            ["bbb", "CS102", "", "李老师", 3, "x", 4, 1, 16, ""],
            ["", "", "", "", "", "", "", "", "", ""],  # 空行自动跳过
            ["bbb", "CS102", "", "", 3, 3, 4, 1, 16, ""],
        ]
    )
    resp = await _import(client, seeded.admin_headers, content)
    data = resp.json()["data"]
    assert data["total_rows"] == 11  # 空行不计入
    assert data["success_rows"] == 1
    assert data["failed_rows"] == 10
    assert data["created_classes"] == 1
    assert data["created_enrollments"] == 1

    errors = {item["row"]: item["message"] for item in data["errors"]}
    # 第 1 行表头，数据从第 2 行开始
    assert errors[3] == "用户不存在：nobody"
    assert errors[4] == "只能为学生导入课表：admin"
    assert errors[5] == "课程代码不存在：CS999"
    assert errors[6] == "课程名称与课程代码不匹配：CS101 对应「数据库原理」"
    assert errors[7] == "无法识别星期：周八（应为 1-7 或 周一至周日）"
    assert errors[8] == "星期应为 1-7（周一到周日）"
    assert errors[9] == "开始节次不能晚于结束节次"
    assert errors[10] == "起始周不能晚于结束周"
    assert errors[11] == "开始节次应为整数：x"
    assert errors[13] == "请输入任课教师"

    db.expire_all()
    assert (
        db.query(CourseClass)
        .filter(
            CourseClass.course_id == seeded.course_ds.id,
            CourseClass.start_week == 1,
            CourseClass.end_week == 16,
        )
        .count()
        == 1
    )


async def test_import_rejects_bad_files_and_headers(client, seeded):
    wrong_ext = await _import(
        client, seeded.admin_headers, b"abc", filename="classes.csv"
    )
    assert wrong_ext.json()["message"] == "仅支持 .xlsx 格式的 Excel 文件"

    empty = await _import(client, seeded.admin_headers, b"")
    assert empty.json()["message"] == "上传的文件为空"

    broken = await _import(client, seeded.admin_headers, b"not-an-xlsx")
    assert broken.json()["message"] == "无法解析 Excel 文件，请使用模板重新填写"

    missing_headers = _xlsx_bytes([["aaa", "周二"]], headers=["用户名", "星期"])
    resp = await _import(client, seeded.admin_headers, missing_headers)
    assert "Excel 缺少列" in resp.json()["message"]
    assert "课程代码/课程名称" in resp.json()["message"]

    only_header = _xlsx_bytes([])
    resp = await _import(client, seeded.admin_headers, only_header)
    assert resp.json()["message"] == "Excel 中没有可导入的数据行"


async def test_import_rejects_too_many_rows(client, seeded, monkeypatch):
    monkeypatch.setattr(schedule_service, "MAX_IMPORT_ROWS", 2)
    content = _xlsx_bytes(
        [
            ["aaa", "CS101", "", "张老师", "周二", 1, 2, 1, 20, "实验楼A301"],
            ["bbb", "CS101", "", "张老师", "周二", 1, 2, 1, 20, "实验楼A301"],
            ["aaa", "CS102", "", "李老师", "周三", 3, 4, 1, 16, "教学楼B205"],
        ]
    )
    resp = await _import(client, seeded.admin_headers, content)
    assert resp.json()["message"] == "单次最多导入 2 行，请拆分后分批上传"


async def test_download_import_template(client, seeded):
    resp = await client.get(
        "/api/course-classes/template", headers=seeded.admin_headers
    )
    assert resp.status_code == 200
    assert "spreadsheetml" in resp.headers["content-type"]
    workbook = load_workbook(BytesIO(resp.content))
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    assert list(rows[0]) == IMPORT_HEADERS
    assert rows[1][0] == "aaa"
    assert rows[1][1] == "CS101"
    assert len(rows) == 3


def test_parse_weekday_variants():
    assert schedule_service._parse_weekday(1) == 1
    assert schedule_service._parse_weekday("7") == 7
    assert schedule_service._parse_weekday("周三") == 3
    assert schedule_service._parse_weekday("星期四") == 4
    assert schedule_service._parse_weekday("周日") == 7
    assert schedule_service._parse_weekday("Mon") == 1
