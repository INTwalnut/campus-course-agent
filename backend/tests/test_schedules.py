"""课表接口测试：数据隔离、管理员排课与日期过滤。"""

from app.services.schedule_service import list_schedules_as_dict


async def test_student_only_sees_own_schedules(client, seeded):
    resp = await client.get("/api/schedules", headers=seeded.aaa_headers)
    data = resp.json()["data"]
    assert data["total"] == 1
    assert data["list"][0]["user_id"] == seeded.stu_a.id
    assert data["list"][0]["course_name"] == "数据库原理"


async def test_student_cannot_peek_other_schedule_via_user_id(client, seeded):
    """学生 A 传 user_id=B 也只会返回自己的课表，看不到学生 B 的数据。"""
    resp = await client.get(
        "/api/schedules",
        headers=seeded.aaa_headers,
        params={"user_id": seeded.stu_b.id},
    )
    data = resp.json()["data"]
    assert data["total"] == 1
    assert all(item["user_id"] == seeded.stu_a.id for item in data["list"])
    assert all(item["user_id"] != seeded.stu_b.id for item in data["list"])


async def test_admin_can_filter_schedules_by_user(client, seeded):
    all_resp = await client.get("/api/schedules", headers=seeded.admin_headers)
    assert all_resp.json()["data"]["total"] == 2

    b_resp = await client.get(
        "/api/schedules",
        headers=seeded.admin_headers,
        params={"user_id": seeded.stu_b.id},
    )
    data = b_resp.json()["data"]
    assert data["total"] == 1
    assert data["list"][0]["user_id"] == seeded.stu_b.id
    assert data["list"][0]["course_name"] == "数据结构"


async def test_student_schedule_date_filter(client, seeded):
    match = await client.get(
        "/api/schedules",
        headers=seeded.aaa_headers,
        params={"date": "2026-12-15"},
    )
    assert match.json()["data"]["total"] == 1

    empty = await client.get(
        "/api/schedules",
        headers=seeded.aaa_headers,
        params={"date": "2026-12-16"},
    )
    assert empty.json()["data"]["total"] == 0


async def test_admin_creates_schedule(client, seeded):
    resp = await client.post(
        "/api/schedules",
        headers=seeded.admin_headers,
        json={
            "user_id": seeded.stu_a.id,
            "class_date": "2026-12-17",
            "period": "第5-6节",
            "course_id": seeded.course_ds.id,
            "location": "教学楼B205",
        },
    )
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["course_name"] == "数据结构"
    assert body["data"]["username"] == "aaa"
    assert body["data"]["class_date"] == "2026-12-17"


async def test_cannot_schedule_for_non_student(client, seeded):
    resp = await client.post(
        "/api/schedules",
        headers=seeded.admin_headers,
        json={
            "user_id": seeded.admin.id,
            "class_date": "2026-12-17",
            "period": "第1-2节",
            "course_id": seeded.course_ds.id,
            "location": "教学楼B205",
        },
    )
    assert resp.json()["message"] == "只能给学生安排课表"


async def test_create_schedule_missing_user_or_course(client, seeded):
    payload = {
        "user_id": 9999,
        "class_date": "2026-12-17",
        "period": "第1-2节",
        "course_id": seeded.course_ds.id,
        "location": "x",
    }
    missing_user = await client.post(
        "/api/schedules", headers=seeded.admin_headers, json=payload
    )
    assert missing_user.json()["message"] == "用户不存在"

    payload["user_id"] = seeded.stu_a.id
    payload["course_id"] = 9999
    missing_course = await client.post(
        "/api/schedules", headers=seeded.admin_headers, json=payload
    )
    assert missing_course.json()["message"] == "课程不存在"


async def test_admin_updates_schedule(client, seeded):
    schedule_id = seeded.schedule_a.id

    updated = await client.put(
        f"/api/schedules/{schedule_id}",
        headers=seeded.admin_headers,
        json={"location": "实验楼A302"},
    )
    assert updated.json()["data"]["location"] == "实验楼A302"
    assert updated.json()["data"]["period"] == "第1-2节"

    bad_user = await client.put(
        f"/api/schedules/{schedule_id}",
        headers=seeded.admin_headers,
        json={"user_id": seeded.admin.id},
    )
    assert bad_user.json()["message"] == "只能给学生安排课表"

    bad_course = await client.put(
        f"/api/schedules/{schedule_id}",
        headers=seeded.admin_headers,
        json={"course_id": 9999},
    )
    assert bad_course.json()["message"] == "课程不存在"

    missing = await client.put(
        "/api/schedules/9999", headers=seeded.admin_headers, json={"location": "x"}
    )
    assert missing.json()["message"] == "课表不存在"


async def test_admin_deletes_schedule(client, seeded):
    resp = await client.delete(
        f"/api/schedules/{seeded.schedule_b.id}", headers=seeded.admin_headers
    )
    assert resp.json()["code"] == 200

    again = await client.delete(
        f"/api/schedules/{seeded.schedule_b.id}", headers=seeded.admin_headers
    )
    assert again.json()["message"] == "课表不存在"


async def test_student_cannot_manage_schedules(client, seeded):
    payload = {
        "user_id": seeded.stu_a.id,
        "class_date": "2026-12-17",
        "period": "第1-2节",
        "course_id": seeded.course_ds.id,
        "location": "x",
    }
    created = await client.post(
        "/api/schedules", headers=seeded.aaa_headers, json=payload
    )
    assert created.json()["code"] == 403

    updated = await client.put(
        f"/api/schedules/{seeded.schedule_a.id}",
        headers=seeded.aaa_headers,
        json={"location": "x"},
    )
    assert updated.json()["code"] == 403

    deleted = await client.delete(
        f"/api/schedules/{seeded.schedule_a.id}", headers=seeded.aaa_headers
    )
    assert deleted.json()["code"] == 403


def test_list_schedules_as_dict_formats_and_scopes_by_user(db, seeded):
    items = list_schedules_as_dict(db, seeded.stu_a.id, "2026-12-15")
    assert items == [
        {
            "date": "2026-12-15",
            "period": "第1-2节",
            "course_id": seeded.course_db.id,
            "course_name": "数据库原理",
            "location": "实验楼A301",
        }
    ]

    # 不传日期返回该用户全部课表；其他日期为空
    assert len(list_schedules_as_dict(db, seeded.stu_a.id, None)) == 1
    assert list_schedules_as_dict(db, seeded.stu_b.id, "2026-12-15") == []
