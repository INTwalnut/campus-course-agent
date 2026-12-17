"""课表查询测试：教学班按周次展开、数据隔离与日期/周次筛选。"""

from datetime import date, timedelta

import pytest

from app.common.exceptions import BusinessException
from app.models.course_class import CourseClass, StudentCourseClass
from app.services import schedule_service
from app.services.schedule_service import list_schedules_as_dict, week_no_of


def test_week_no_of_uses_semester_start():
    # 学期起点 2026-08-31（周一），12-15 是周二、第 16 周
    assert week_no_of(date(2026, 8, 31)) == 1
    assert week_no_of(date(2026, 12, 15)) == 16
    assert week_no_of(date(2026, 8, 30)) == 0


def test_semester_start_normalizes_configured_date(monkeypatch):
    monkeypatch.setattr(schedule_service.settings, "SEMESTER_START_DATE", "2026-09-02")
    # 配置成周三也按所在周的周一计算
    assert schedule_service.semester_start_date(date(2026, 12, 17)) == date(2026, 8, 31)


def test_semester_start_rejects_bad_config(monkeypatch):
    monkeypatch.setattr(schedule_service.settings, "SEMESTER_START_DATE", "2026/09/01")
    with pytest.raises(BusinessException, match="SEMESTER_START_DATE"):
        schedule_service.semester_start_date()


def test_resolve_schedule_range_modes():
    reference = date(2026, 12, 17)  # 周四，第 16 周
    assert schedule_service.resolve_schedule_range(date(2026, 12, 15), None, reference) == (
        date(2026, 12, 15),
        date(2026, 12, 15),
    )
    assert schedule_service.resolve_schedule_range(None, 16, reference) == (
        date(2026, 12, 14),
        date(2026, 12, 20),
    )
    # 都不传默认当前周
    assert schedule_service.resolve_schedule_range(None, None, reference) == (
        date(2026, 12, 14),
        date(2026, 12, 20),
    )
    with pytest.raises(BusinessException, match="周次应在"):
        schedule_service.resolve_schedule_range(None, 99, reference)


async def test_student_only_sees_own_schedules(client, seeded):
    resp = await client.get(
        "/api/schedules", headers=seeded.aaa_headers, params={"date": "2026-12-15"}
    )
    data = resp.json()["data"]
    assert data["total"] == 1
    item = data["list"][0]
    assert item["user_id"] == seeded.stu_a.id
    assert item["username"] == "aaa"
    assert item["user_name"] == "小白"
    assert item["course_name"] == "数据库原理"
    assert item["teacher"] == "张老师"
    assert item["date"] == "2026-12-15"
    assert item["weekday"] == 2
    assert item["weekday_label"] == "周二"
    assert item["week_no"] == 16
    assert item["period"] == "第1-2节"
    assert item["location"] == "实验楼A301"
    assert item["class_id"] == seeded.class_a.id


async def test_student_cannot_peek_other_schedule_via_user_id(client, seeded):
    """学生 A 传 user_id=B 也只会返回自己的课表，看不到学生 B 的数据。"""
    resp = await client.get(
        "/api/schedules",
        headers=seeded.aaa_headers,
        params={"user_id": seeded.stu_b.id, "date": "2026-12-16"},
    )
    data = resp.json()["data"]
    assert data["total"] == 0
    assert all(item["user_id"] == seeded.stu_a.id for item in data["list"])


async def test_admin_can_filter_schedules_by_user(client, seeded):
    all_resp = await client.get(
        "/api/schedules",
        headers=seeded.admin_headers,
        params={"date": "2026-12-16"},
    )
    assert all_resp.json()["data"]["total"] == 1

    b_resp = await client.get(
        "/api/schedules",
        headers=seeded.admin_headers,
        params={"user_id": seeded.stu_b.id, "date": "2026-12-16"},
    )
    data = b_resp.json()["data"]
    assert data["total"] == 1
    assert data["list"][0]["user_id"] == seeded.stu_b.id
    assert data["list"][0]["course_name"] == "数据结构"
    assert data["list"][0]["teacher"] == "李老师"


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


async def test_schedule_outside_week_range_returns_empty(client, seeded):
    # 2027-02-01 已是第 23 周，超出教学班 1-20 周
    resp = await client.get(
        "/api/schedules",
        headers=seeded.aaa_headers,
        params={"date": "2027-02-01"},
    )
    assert resp.json()["data"]["total"] == 0


async def test_week_filter_expands_whole_week(client, seeded):
    resp = await client.get(
        "/api/schedules",
        headers=seeded.aaa_headers,
        params={"week": 16},
    )
    data = resp.json()["data"]
    assert data["total"] == 1
    assert data["list"][0]["date"] == "2026-12-15"

    empty = await client.get(
        "/api/schedules",
        headers=seeded.aaa_headers,
        params={"week": 21},
    )
    assert empty.json()["data"]["total"] == 0


async def test_default_query_returns_current_week(client, db, seeded, monkeypatch):
    """不传 date/week 时默认展开当前周：当天命中的教学班会出现在结果里。"""
    today = date.today()
    monday = today - timedelta(days=today.isoweekday() - 1)
    monkeypatch.setattr(schedule_service.settings, "SEMESTER_START_DATE", monday.isoformat())
    extra = CourseClass(
        course_id=seeded.course_db.id,
        teacher="王老师",
        weekday=today.isoweekday(),
        start_period=5,
        end_period=6,
        start_week=1,
        end_week=2,
        location="综合楼C101",
    )
    db.add(extra)
    db.commit()
    db.refresh(extra)
    db.add(StudentCourseClass(user_id=seeded.stu_a.id, class_id=extra.id))
    db.commit()

    resp = await client.get("/api/schedules", headers=seeded.aaa_headers)
    data = resp.json()["data"]
    # 本周（重新设为第 1 周）包含原有周二的数据库原理与新增的当天课程
    assert data["total"] == 2
    target = next(item for item in data["list"] if item["class_id"] == extra.id)
    assert target["date"] == today.isoformat()
    assert target["course_name"] == "数据库原理"
    assert target["teacher"] == "王老师"
    assert target["week_no"] == 1


async def test_week_zero_rejected_by_validation(client, seeded):
    resp = await client.get(
        "/api/schedules", headers=seeded.aaa_headers, params={"week": 0}
    )
    assert resp.status_code == 422


async def test_schedule_query_requires_login(client):
    resp = await client.get("/api/schedules")
    assert resp.status_code == 401


def test_list_schedules_as_dict_formats_and_scopes_by_user(db, seeded):
    items = list_schedules_as_dict(db, seeded.stu_a.id, "2026-12-15")
    assert items == [
        {
            "date": "2026-12-15",
            "weekday": 2,
            "weekday_label": "周二",
            "week_no": 16,
            "period": "第1-2节",
            "start_period": 1,
            "end_period": 2,
            "course_id": seeded.course_db.id,
            "course_name": "数据库原理",
            "teacher": "张老师",
            "location": "实验楼A301",
        }
    ]
    # 其他日期没有课；学生 B 的课表不会被混进来
    assert list_schedules_as_dict(db, seeded.stu_a.id, "2026-12-16") == []
    assert list_schedules_as_dict(db, seeded.stu_b.id, "2026-12-15") == []


def test_list_schedules_as_dict_rejects_bad_date(db, seeded):
    with pytest.raises(BusinessException, match="日期格式"):
        list_schedules_as_dict(db, seeded.stu_a.id, "2026/12/15")
