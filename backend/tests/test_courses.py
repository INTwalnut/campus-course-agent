"""课程管理测试：管理员 CRUD、唯一性校验与权限。"""


async def test_admin_lists_courses(client, seeded):
    resp = await client.get("/api/courses", headers=seeded.admin_headers)
    body = resp.json()
    assert body["code"] == 200
    assert {item["code"] for item in body["data"]} == {"CS101", "CS102"}


async def test_student_cannot_list_courses(client, seeded):
    resp = await client.get("/api/courses", headers=seeded.aaa_headers)
    assert resp.json()["code"] == 403


async def test_admin_lists_courses_with_keyword(client, seeded):
    resp = await client.get(
        "/api/courses", headers=seeded.admin_headers, params={"keywords": "结构"}
    )
    data = resp.json()["data"]
    assert len(data) == 1
    assert data[0]["name"] == "数据结构"


async def test_admin_create_course_and_duplicate_code_rejected(client, seeded):
    created = await client.post(
        "/api/courses",
        headers=seeded.admin_headers,
        json={"name": "操作系统", "code": "CS103", "description": "进程与调度"},
    )
    body = created.json()
    assert body["code"] == 200
    assert body["data"]["code"] == "CS103"

    duplicate = await client.post(
        "/api/courses",
        headers=seeded.admin_headers,
        json={"name": "操作系统2", "code": "CS103"},
    )
    assert duplicate.json()["message"] == "课程编码已存在"


async def test_admin_create_course_blank_code_rejected(client, seeded):
    resp = await client.post(
        "/api/courses", headers=seeded.admin_headers, json={"name": "x", "code": "   "}
    )
    assert resp.json()["message"] == "课程编码必传"


async def test_admin_update_course_and_code_conflict(client, seeded):
    course_id = seeded.course_db.id
    updated = await client.put(
        f"/api/courses/{course_id}",
        headers=seeded.admin_headers,
        json={"description": "新描述"},
    )
    assert updated.json()["data"]["description"] == "新描述"

    conflict = await client.put(
        f"/api/courses/{course_id}",
        headers=seeded.admin_headers,
        json={"code": "CS102"},
    )
    assert conflict.json()["message"] == "课程编号已存在"


async def test_admin_update_missing_course_rejected(client, seeded):
    resp = await client.put(
        "/api/courses/9999", headers=seeded.admin_headers, json={"name": "x"}
    )
    assert resp.json()["message"] == "课程不存在"


async def test_admin_delete_course(client, seeded):
    resp = await client.delete(
        f"/api/courses/{seeded.course_ds.id}", headers=seeded.admin_headers
    )
    assert resp.json()["code"] == 200

    listed = await client.get("/api/courses", headers=seeded.admin_headers)
    assert [item["code"] for item in listed.json()["data"]] == ["CS101"]

    gone = await client.delete(
        f"/api/courses/{seeded.course_ds.id}", headers=seeded.admin_headers
    )
    assert gone.json()["message"] == "课程不存在"


def test_match_courses_by_exact_name_contains_and_code(db, seeded):
    """检索按课程过滤时的课程名匹配：精确名优先，其次名称包含、再按编码。"""
    from app.services import course_service

    exact = course_service.match_courses(db, "数据结构")
    assert [course.name for course in exact] == ["数据结构"]

    fuzzy = course_service.match_courses(db, "数据")
    assert {course.name for course in fuzzy} == {"数据库原理", "数据结构"}

    by_code = course_service.match_courses(db, "CS101")
    assert [course.name for course in by_code] == ["数据库原理"]

    assert course_service.match_courses(db, "") == []
    assert course_service.match_courses(db, None) == []
    assert course_service.match_courses(db, "不存在的课程") == []
