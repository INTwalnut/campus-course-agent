"""学习计划测试：数据隔离、内容校验与同轮幂等（turn_id）。"""

import pytest

from app.common.exceptions import BusinessException
from app.models.study_plan import StudyPlan
from app.schemas.study_plan import StudyPlanCreateRequest
from app.services import study_plan_service


async def test_student_only_sees_own_plans(client, seeded):
    # 学生 A 没有计划；即使传 user_id=B 也看不到 B 的计划
    a_resp = await client.get(
        "/api/study-plans",
        headers=seeded.aaa_headers,
        params={"user_id": seeded.stu_b.id},
    )
    assert a_resp.json()["data"]["total"] == 0

    b_resp = await client.get("/api/study-plans", headers=seeded.bbb_headers)
    data = b_resp.json()["data"]
    assert data["total"] == 1
    assert data["list"][0]["content"] == "小黑的私有学习计划"


async def test_create_and_list_study_plan(client, seeded):
    created = await client.post(
        "/api/study-plans",
        headers=seeded.aaa_headers,
        json={"content": "周一复习数据库事务"},
    )
    body = created.json()
    assert body["code"] == 200
    assert body["data"]["content"] == "周一复习数据库事务"

    listed = await client.get("/api/study-plans", headers=seeded.aaa_headers)
    data = listed.json()["data"]
    assert data["total"] == 1
    assert data["list"][0]["content"] == "周一复习数据库事务"


async def test_create_plan_empty_content_rejected(client, seeded):
    resp = await client.post(
        "/api/study-plans", headers=seeded.aaa_headers, json={"content": "   "}
    )
    assert resp.json()["message"] == "请输入学习计划内容"


async def test_create_plan_too_long_rejected(client, seeded):
    resp = await client.post(
        "/api/study-plans",
        headers=seeded.aaa_headers,
        json={"content": "a" * 2001},
    )
    assert "2000" in resp.json()["message"]


async def test_delete_own_plan_and_cannot_delete_others(client, seeded):
    mine = await client.post(
        "/api/study-plans", headers=seeded.aaa_headers, json={"content": "我的计划"}
    )
    plan_id = mine.json()["data"]["id"]

    # A 删除 B 的计划会被当作“不存在”拒绝
    other = await client.delete(
        f"/api/study-plans/{seeded.plan_b.id}", headers=seeded.aaa_headers
    )
    assert other.json()["message"] == "学习计划不存在"

    deleted = await client.delete(
        f"/api/study-plans/{plan_id}", headers=seeded.aaa_headers
    )
    assert deleted.json()["code"] == 200

    listed = await client.get("/api/study-plans", headers=seeded.aaa_headers)
    assert listed.json()["data"]["total"] == 0


def test_create_plan_for_turn_saves_once(db, seeded):
    row = study_plan_service.create_plan_for_turn(
        db, seeded.stu_a.id, "  计划正文  ", "a" * 32
    )
    assert row.id is not None
    assert row.content == "计划正文"
    assert row.turn_id == "a" * 32
    assert row.user_id == seeded.stu_a.id


def test_create_plan_for_turn_second_save_same_turn_rejected(db, seeded):
    """同一 user_id + turn_id 第二次保存被拒，只落一条。"""
    study_plan_service.create_plan_for_turn(db, seeded.stu_a.id, "第一版", "b" * 32)
    with pytest.raises(BusinessException, match="本轮对话已保存过学习计划"):
        study_plan_service.create_plan_for_turn(db, seeded.stu_a.id, "第二版", "b" * 32)

    count = (
        db.query(StudyPlan)
        .filter(StudyPlan.user_id == seeded.stu_a.id, StudyPlan.turn_id == "b" * 32)
        .count()
    )
    assert count == 1


def test_create_plan_for_turn_same_turn_id_is_per_user(db, seeded):
    study_plan_service.create_plan_for_turn(db, seeded.stu_a.id, "A 的计划", "c" * 32)
    row = study_plan_service.create_plan_for_turn(
        db, seeded.stu_b.id, "B 的计划", "c" * 32
    )
    assert row.user_id == seeded.stu_b.id


def test_create_plan_for_turn_validates_content(db, seeded):
    with pytest.raises(BusinessException, match="学习计划内容不能为空"):
        study_plan_service.create_plan_for_turn(db, seeded.stu_a.id, "  ", "d" * 32)
    with pytest.raises(BusinessException, match="不能超过"):
        study_plan_service.create_plan_for_turn(
            db, seeded.stu_a.id, "x" * 2001, "d" * 32
        )


def test_manual_plans_with_null_turn_id_not_limited(db, seeded):
    """手工保存的计划 turn_id 为空，不受“同轮只存一次”的约束。"""
    study_plan_service.create_study_plan(
        db, seeded.stu_a, StudyPlanCreateRequest(content="手工计划 1")
    )
    study_plan_service.create_study_plan(
        db, seeded.stu_a, StudyPlanCreateRequest(content="手工计划 2")
    )
    count = (
        db.query(StudyPlan)
        .filter(StudyPlan.user_id == seeded.stu_a.id, StudyPlan.turn_id.is_(None))
        .count()
    )
    assert count == 2
