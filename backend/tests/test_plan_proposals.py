"""两阶段保存测试：模型只生成待确认提案，用户确认后才写入学习计划。"""

import pytest

from app.common.exceptions import BusinessException
from app.models.plan_proposal import PlanProposal
from app.models.study_plan import StudyPlan
from app.services import conversation_service, study_plan_service


def _propose(db, user_id, content="明天上午复习数据库原理", turn_id="1" * 32):
    return study_plan_service.propose_plan(db, user_id, content, turn_id)


def test_propose_creates_pending_proposal_without_saving_plan(db, seeded):
    proposal = _propose(db, seeded.stu_a.id)
    assert proposal.id is not None
    assert proposal.status == study_plan_service.PROPOSAL_PENDING
    assert proposal.content == "明天上午复习数据库原理"
    assert proposal.plan_id is None
    assert (
        db.query(StudyPlan).filter(StudyPlan.user_id == seeded.stu_a.id).count() == 0
    )


def test_propose_same_turn_returns_same_proposal(db, seeded):
    first = _propose(db, seeded.stu_a.id, "第一版", "2" * 32)
    second = _propose(db, seeded.stu_a.id, "第二版", "2" * 32)
    assert second.id == first.id
    assert second.content == "第一版"
    assert (
        db.query(PlanProposal).filter(PlanProposal.user_id == seeded.stu_a.id).count()
        == 1
    )


def test_propose_validates_content(db, seeded):
    with pytest.raises(BusinessException, match="学习计划内容不能为空"):
        study_plan_service.propose_plan(db, seeded.stu_a.id, "  ", "3" * 32)
    with pytest.raises(BusinessException, match="不能超过"):
        study_plan_service.propose_plan(db, seeded.stu_a.id, "x" * 2001, "3" * 32)


def test_propose_same_turn_id_is_per_user(db, seeded):
    a = _propose(db, seeded.stu_a.id, "A 的计划", "4" * 32)
    b = _propose(db, seeded.stu_b.id, "B 的计划", "4" * 32)
    assert a.id != b.id


def test_propose_handles_concurrent_unique_conflict(db, seeded, monkeypatch):
    """模拟并发：存在性检查没看到对方，提交时撞上唯一约束，回查返回已有提案。"""
    turn_id = "5" * 32
    db.add(
        PlanProposal(
            user_id=seeded.stu_a.id,
            turn_id=turn_id,
            content="并发提案",
            status=study_plan_service.PROPOSAL_PENDING,
        )
    )
    db.commit()

    real_find = study_plan_service._find_proposal_by_turn
    calls = {"count": 0}

    def racing_find(session, user_id, tid):
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return real_find(session, user_id, tid)

    monkeypatch.setattr(study_plan_service, "_find_proposal_by_turn", racing_find)
    row = study_plan_service.propose_plan(db, seeded.stu_a.id, "后到提案", turn_id)
    assert calls["count"] == 2
    assert row.content == "并发提案"
    assert (
        db.query(PlanProposal)
        .filter(
            PlanProposal.user_id == seeded.stu_a.id, PlanProposal.turn_id == turn_id
        )
        .count()
        == 1
    )


def test_confirm_creates_plan_and_marks_proposal(db, seeded):
    proposal = _propose(db, seeded.stu_a.id, "明天复习数据库原理", "6" * 32)
    plan = study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    assert plan.user_id == seeded.stu_a.id
    assert plan.content == "明天复习数据库原理"
    assert plan.turn_id == "6" * 32
    db.refresh(proposal)
    assert proposal.status == study_plan_service.PROPOSAL_CONFIRMED
    assert proposal.plan_id == plan.id


def test_confirm_twice_is_idempotent(db, seeded):
    proposal = _propose(db, seeded.stu_a.id, "复习计划", "7" * 32)
    first = study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    second = study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    assert second.id == first.id
    assert (
        db.query(StudyPlan).filter(StudyPlan.user_id == seeded.stu_a.id).count() == 1
    )


def test_confirm_other_users_proposal_rejected(db, seeded):
    proposal = _propose(db, seeded.stu_a.id)
    with pytest.raises(BusinessException, match="待确认的学习计划不存在"):
        study_plan_service.confirm_proposal(db, seeded.stu_b.id, proposal.id)
    assert (
        db.query(StudyPlan).filter(StudyPlan.user_id == seeded.stu_a.id).count() == 0
    )


def test_confirm_reuses_existing_plan_for_turn(db, seeded):
    """同轮计划已存在（例如另一个并发请求已写入）时，确认按幂等返回已有计划。"""
    turn_id = "8" * 32
    proposal = _propose(db, seeded.stu_a.id, "复习计划", turn_id)
    existing = study_plan_service.create_plan_for_turn(
        db, seeded.stu_a.id, "已保存计划", turn_id
    )
    plan = study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    assert plan.id == existing.id
    db.refresh(proposal)
    assert proposal.status == study_plan_service.PROPOSAL_CONFIRMED
    assert proposal.plan_id == existing.id


def test_cancel_pending_proposal_blocks_confirm(db, seeded):
    proposal = _propose(db, seeded.stu_a.id)
    cancelled = study_plan_service.cancel_proposal(db, seeded.stu_a.id, proposal.id)
    assert cancelled.status == study_plan_service.PROPOSAL_CANCELLED
    with pytest.raises(BusinessException, match="该计划已取消，无法保存"):
        study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    assert (
        db.query(StudyPlan).filter(StudyPlan.user_id == seeded.stu_a.id).count() == 0
    )


def test_cancel_confirmed_proposal_rejected(db, seeded):
    proposal = _propose(db, seeded.stu_a.id, "复习计划", "9" * 32)
    study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    with pytest.raises(BusinessException, match="该计划已保存，无法取消"):
        study_plan_service.cancel_proposal(db, seeded.stu_a.id, proposal.id)


def test_cancel_twice_is_idempotent_and_isolated(db, seeded):
    proposal = _propose(db, seeded.stu_a.id, "复习计划", "b" * 32)
    study_plan_service.cancel_proposal(db, seeded.stu_a.id, proposal.id)
    again = study_plan_service.cancel_proposal(db, seeded.stu_a.id, proposal.id)
    assert again.status == study_plan_service.PROPOSAL_CANCELLED
    with pytest.raises(BusinessException, match="待确认的学习计划不存在"):
        study_plan_service.cancel_proposal(db, seeded.stu_b.id, proposal.id)


async def test_confirm_and_cancel_proposal_api(client, db, seeded):
    proposal = _propose(db, seeded.stu_a.id, "明天复习数据库原理", "c" * 32)

    # 未登录与查看/确认他人提案都被拒绝
    assert (
        await client.post(f"/api/study-plans/proposals/{proposal.id}/confirm")
    ).status_code == 401
    other = await client.post(
        f"/api/study-plans/proposals/{proposal.id}/confirm",
        headers=seeded.bbb_headers,
    )
    assert other.json()["message"] == "待确认的学习计划不存在"

    resp = await client.post(
        f"/api/study-plans/proposals/{proposal.id}/confirm",
        headers=seeded.aaa_headers,
    )
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["content"] == "明天复习数据库原理"

    # 重复确认幂等：返回同一条计划
    again = await client.post(
        f"/api/study-plans/proposals/{proposal.id}/confirm",
        headers=seeded.aaa_headers,
    )
    assert again.json()["data"]["id"] == body["data"]["id"]

    # 已保存的计划不能取消
    cancel = await client.post(
        f"/api/study-plans/proposals/{proposal.id}/cancel",
        headers=seeded.aaa_headers,
    )
    assert cancel.json()["message"] == "该计划已保存，无法取消"

    listed = await client.get("/api/study-plans", headers=seeded.aaa_headers)
    assert listed.json()["data"]["total"] == 1


async def test_cancel_pending_proposal_api(client, db, seeded):
    proposal = _propose(db, seeded.stu_a.id, "复习计划", "d" * 32)
    resp = await client.post(
        f"/api/study-plans/proposals/{proposal.id}/cancel",
        headers=seeded.aaa_headers,
    )
    assert resp.json()["data"]["status"] == "cancelled"
    assert (
        db.query(StudyPlan).filter(StudyPlan.user_id == seeded.stu_a.id).count() == 0
    )


def test_list_messages_attaches_proposal_and_delete_cleans_it(db, seeded):
    conversation = conversation_service.create_conversation(db, seeded.stu_a.id)
    turn_id = "e" * 32
    conversation_service.append_exchange(
        db,
        conversation,
        question="帮我排计划并保存",
        answer="计划已生成，请点击确认保存。",
        turn_id=turn_id,
    )
    proposal = _propose(db, seeded.stu_a.id, "复习计划", turn_id)

    messages = conversation_service.list_messages(db, seeded.stu_a.id, conversation.id)
    user_msg = next(m for m in messages if m.role == "user")
    assistant = next(m for m in messages if m.role == "assistant")
    assert user_msg.plan_proposal is None
    assert assistant.plan_proposal is not None
    assert assistant.plan_proposal.id == proposal.id
    assert assistant.plan_proposal.status == "pending"

    study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    messages = conversation_service.list_messages(db, seeded.stu_a.id, conversation.id)
    assistant = next(m for m in messages if m.role == "assistant")
    assert assistant.plan_proposal.status == "confirmed"
    assert assistant.plan_proposal.plan_id is not None

    # 删除会话清理该轮提案，但已保存的学习计划保留
    conversation_service.delete_conversation(db, seeded.stu_a.id, conversation.id)
    assert (
        db.query(PlanProposal).filter(PlanProposal.user_id == seeded.stu_a.id).count()
        == 0
    )
    assert (
        db.query(StudyPlan).filter(StudyPlan.user_id == seeded.stu_a.id).count() == 1
    )


async def test_messages_api_returns_plan_proposal(client, db, seeded):
    conversation = conversation_service.create_conversation(db, seeded.stu_a.id)
    turn_id = "f" * 32
    conversation_service.append_exchange(
        db,
        conversation,
        question="帮我排计划并保存",
        answer="计划已生成，请点击确认保存。",
        turn_id=turn_id,
    )
    proposal = _propose(db, seeded.stu_a.id, "复习计划", turn_id)

    resp = await client.get(
        f"/api/chat/conversations/{conversation.id}/messages",
        headers=seeded.aaa_headers,
    )
    messages = resp.json()["data"]
    assistant = next(m for m in messages if m["role"] == "assistant")
    assert assistant["plan_proposal"]["id"] == proposal.id
    assert assistant["plan_proposal"]["status"] == "pending"
    assert assistant["plan_proposal"]["content"] == "复习计划"
