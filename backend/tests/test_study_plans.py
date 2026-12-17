"""学习计划测试：数据隔离、内容校验、同轮幂等（turn_id）与唯一约束兜底。"""

import pytest
from sqlalchemy.exc import IntegrityError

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


def test_unique_constraint_blocks_duplicate_user_turn(db, seeded):
    """绕过应用层检查直接插两条，数据库唯一约束也会拦住第二条。"""
    turn_id = "e" * 32
    db.add(StudyPlan(user_id=seeded.stu_a.id, content="第一条", turn_id=turn_id))
    db.commit()

    db.add(StudyPlan(user_id=seeded.stu_a.id, content="第二条", turn_id=turn_id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    count = (
        db.query(StudyPlan)
        .filter(StudyPlan.user_id == seeded.stu_a.id, StudyPlan.turn_id == turn_id)
        .count()
    )
    assert count == 1


def test_unique_constraint_allows_multiple_null_turn_ids(db, seeded):
    """唯一约束包含可空的 turn_id：多条手工计划（turn_id 为 NULL）互不冲突。"""
    db.add_all(
        [
            StudyPlan(user_id=seeded.stu_a.id, content="手工计划 A"),
            StudyPlan(user_id=seeded.stu_a.id, content="手工计划 B"),
        ]
    )
    db.commit()
    count = (
        db.query(StudyPlan)
        .filter(StudyPlan.user_id == seeded.stu_a.id, StudyPlan.turn_id.is_(None))
        .count()
    )
    assert count == 2


def test_create_plan_for_turn_handles_concurrent_unique_conflict(
    db, seeded, monkeypatch
):
    """模拟并发：存在性检查没看到对方，提交时撞上唯一约束，返回业务提示而非 500。"""
    turn_id = "f" * 32
    # 另一个并发请求已经先落库
    db.add(StudyPlan(user_id=seeded.stu_a.id, content="并发写入", turn_id=turn_id))
    db.commit()

    real_find = study_plan_service._find_plan_by_turn
    calls = {"count": 0}

    def racing_find(session, user_id, tid):
        calls["count"] += 1
        if calls["count"] == 1:
            return None  # 模拟两个请求同时通过存在性检查
        return real_find(session, user_id, tid)

    monkeypatch.setattr(study_plan_service, "_find_plan_by_turn", racing_find)

    with pytest.raises(BusinessException, match="本轮对话已保存过学习计划"):
        study_plan_service.create_plan_for_turn(
            db, seeded.stu_a.id, "后到写入", turn_id
        )

    # 第一次检查 + 冲突回滚后的回查
    assert calls["count"] == 2
    rows = (
        db.query(StudyPlan)
        .filter(StudyPlan.user_id == seeded.stu_a.id, StudyPlan.turn_id == turn_id)
        .all()
    )
    assert len(rows) == 1
    assert rows[0].content == "并发写入"
