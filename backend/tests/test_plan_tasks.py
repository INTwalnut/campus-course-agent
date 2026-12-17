"""学习计划结构化任务测试：任务校验、确认落库、勾选完成与本周完成率。"""

from datetime import date

import pytest

from app.common.exceptions import BusinessException
from app.models.plan_task import PlanTask
from app.models.study_plan import StudyPlan
from app.schemas.study_plan import PlanProposalResponse, StudyPlanCreateRequest
from app.services import study_plan_service


def _task(day="2026-12-15", course="数据库原理", title="复习事务隔离级别", duration=60):
    return {"date": day, "course": course, "title": title, "duration_min": duration}


def _make_plan(db, user_id, tasks, *, content="按任务复习", turn_id="a" * 32):
    proposal = study_plan_service.propose_plan(
        db, user_id, content, turn_id, tasks=tasks
    )
    return study_plan_service.confirm_proposal(db, user_id, proposal.id)


# ---------------------------------------------------------------- 任务规范化


def test_normalize_tasks_trims_and_defaults():
    rows = study_plan_service.normalize_tasks(
        [
            {"date": "2026-12-18", "course": " 数据库原理 ", "title": " 复习索引 ", "duration_min": 45},
            {"date": "2026-12-19", "title": "整理错题"},
            {"date": date(2026, 12, 20), "course": "", "title": "复盘", "duration_min": None},
        ]
    )
    assert rows == [
        {"date": "2026-12-18", "course": "数据库原理", "title": "复习索引", "duration_min": 45},
        {"date": "2026-12-19", "course": None, "title": "整理错题", "duration_min": 30},
        {"date": "2026-12-20", "course": None, "title": "复盘", "duration_min": 30},
    ]
    assert study_plan_service.normalize_tasks(None) == []
    assert study_plan_service.normalize_tasks([]) == []


def test_normalize_tasks_accepts_pydantic_draft():
    from app.schemas.study_plan import PlanTaskDraft

    draft = PlanTaskDraft(date=date(2026, 12, 18), course="数据结构", title="做习题", duration_min=40)
    assert study_plan_service.normalize_tasks([draft]) == [
        {"date": "2026-12-18", "course": "数据结构", "title": "做习题", "duration_min": 40}
    ]


@pytest.mark.parametrize(
    ("task", "message"),
    [
        ("not-a-dict", "第1项任务格式不正确"),
        ({"title": "缺日期"}, "第1项任务缺少日期"),
        ({"date": "2026/12/18", "title": "日期格式错"}, "第1项任务日期格式应为 YYYY-MM-DD"),
        ({"date": "2026-12-18", "title": "  "}, "第1项任务内容不能为空"),
        ({"date": "2026-12-18", "title": "x" * 201}, "第1项任务内容不能超过200字"),
        ({"date": "2026-12-18", "title": "时长太小", "duration_min": 0}, "第1项任务时长应在 1-600 分钟之间"),
        ({"date": "2026-12-18", "title": "时长太大", "duration_min": 601}, "第1项任务时长应在 1-600 分钟之间"),
        ({"date": "2026-12-18", "title": "时长非整数", "duration_min": "abc"}, "第1项任务时长应为整数（分钟）"),
        ({"date": "2026-12-18", "title": "时长小数", "duration_min": 1.5}, "第1项任务时长应为整数（分钟）"),
        ({"date": "2026-12-18", "title": "布尔时长", "duration_min": True}, "第1项任务时长应为整数（分钟）"),
        ({"date": "2026-12-18", "title": "课程名太长", "course": "课" * 101}, "第1项任务课程名称不能超过100字"),
    ],
)
def test_normalize_tasks_rejects_invalid_items(task, message):
    with pytest.raises(BusinessException, match=message):
        study_plan_service.normalize_tasks([task])


def test_normalize_tasks_rejects_too_many():
    tasks = [_task() for _ in range(study_plan_service.MAX_PLAN_TASKS + 1)]
    with pytest.raises(BusinessException, match="不能超过50项"):
        study_plan_service.normalize_tasks(tasks)


# ---------------------------------------------------------------- 提案与确认落库


def test_propose_stores_tasks_and_response_exposes_them(db, seeded):
    proposal = study_plan_service.propose_plan(
        db, seeded.stu_a.id, "计划正文", "b" * 32, tasks=[_task(), _task(day="2026-12-16", course="数据结构", title="做习题", duration=40)]
    )
    assert proposal.tasks == [
        {"date": "2026-12-15", "course": "数据库原理", "title": "复习事务隔离级别", "duration_min": 60},
        {"date": "2026-12-16", "course": "数据结构", "title": "做习题", "duration_min": 40},
    ]
    payload = PlanProposalResponse.model_validate(proposal).model_dump(mode="json")
    assert [item["date"] for item in payload["tasks"]] == ["2026-12-15", "2026-12-16"]
    assert payload["tasks"][0]["course"] == "数据库原理"


def test_propose_second_call_fills_missing_tasks(db, seeded):
    first = study_plan_service.propose_plan(db, seeded.stu_a.id, "计划正文", "c" * 32)
    assert first.tasks is None
    second = study_plan_service.propose_plan(
        db, seeded.stu_a.id, "计划正文", "c" * 32, tasks=[_task()]
    )
    assert second.id == first.id
    assert second.tasks == [
        {"date": "2026-12-15", "course": "数据库原理", "title": "复习事务隔离级别", "duration_min": 60}
    ]


def test_confirm_creates_tasks_with_course_mapping(db, seeded):
    plan = _make_plan(
        db,
        seeded.stu_a.id,
        [
            _task(course="数据库原理"),
            _task(day="2026-12-16", course="数据结构", title="做习题", duration=40),
            _task(day="2026-12-17", course="不存在的课程", title="自由复习", duration=20),
            _task(day="2026-12-18", course=None, title="整理笔记", duration=25),
        ],
    )
    tasks = (
        db.query(PlanTask)
        .filter(PlanTask.plan_id == plan.id)
        .order_by(PlanTask.task_date.asc())
        .all()
    )
    assert len(tasks) == 4
    assert all(task.user_id == seeded.stu_a.id and task.done is False for task in tasks)
    assert tasks[0].course_id == seeded.course_db.id
    assert tasks[1].course_id == seeded.course_ds.id
    assert tasks[2].course_id is None
    assert tasks[3].course_id is None
    assert tasks[0].task_date == date(2026, 12, 15)
    assert tasks[0].title == "复习事务隔离级别"
    assert tasks[0].duration_min == 60


def test_confirm_idempotent_does_not_duplicate_tasks(db, seeded):
    proposal = study_plan_service.propose_plan(
        db, seeded.stu_a.id, "计划正文", "d" * 32, tasks=[_task()]
    )
    first = study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    second = study_plan_service.confirm_proposal(db, seeded.stu_a.id, proposal.id)
    assert first.id == second.id
    assert db.query(PlanTask).filter(PlanTask.plan_id == first.id).count() == 1


def test_manual_plan_with_tasks_and_list_grouping(db, seeded):
    created = study_plan_service.create_study_plan(
        db,
        seeded.stu_a,
        StudyPlanCreateRequest(
            content="手工计划",
            tasks=[
                _task(day="2026-12-18", course="数据库原理"),
                _task(day="2026-12-16", course="数据结构", title="做习题", duration=40),
            ],
        ),
    )
    assert [task.task_date.isoformat() for task in created.tasks] == [
        "2026-12-16",
        "2026-12-18",
    ]
    assert created.tasks[0].course_name == "数据结构"
    assert created.tasks[0].duration_min == 40

    plain = study_plan_service.create_study_plan(
        db, seeded.stu_a, StudyPlanCreateRequest(content="纯文本计划")
    )
    assert plain.tasks == []

    page = study_plan_service.list_page_plans(db, seeded.stu_a, 1, 10)
    by_id = {item.id: item for item in page.list}
    assert len(by_id[created.id].tasks) == 2
    assert by_id[plain.id].tasks == []
    # 学生 B 看不到 A 的计划与任务
    b_page = study_plan_service.list_page_plans(db, seeded.stu_b, 1, 10)
    assert all(item.id != created.id for item in b_page.list)


async def test_manual_plan_with_invalid_tasks_rejected(client, db, seeded):
    # 日期格式不合法在请求体校验阶段就被拒绝（422）
    bad_date = await client.post(
        "/api/study-plans",
        headers=seeded.aaa_headers,
        json={"content": "正文", "tasks": [{"date": "bad", "title": "复习"}]},
    )
    assert bad_date.status_code == 422

    # 其他业务校验由服务层给出明确中文提示
    bad_duration = await client.post(
        "/api/study-plans",
        headers=seeded.aaa_headers,
        json={
            "content": "正文",
            "tasks": [{"date": "2026-12-15", "title": "复习", "duration_min": 0}],
        },
    )
    assert bad_duration.json()["message"] == "第1项任务时长应在 1-600 分钟之间"
    assert db.query(StudyPlan).filter(StudyPlan.user_id == seeded.stu_a.id).count() == 0


def test_delete_plan_removes_tasks(db, seeded):
    plan = _make_plan(db, seeded.stu_a.id, [_task()])
    assert db.query(PlanTask).filter(PlanTask.plan_id == plan.id).count() == 1
    study_plan_service.delete_study_plan(db, seeded.stu_a, plan.id)
    assert db.query(PlanTask).filter(PlanTask.plan_id == plan.id).count() == 0
    assert db.query(StudyPlan).filter(StudyPlan.id == plan.id).count() == 0


# ---------------------------------------------------------------- 任务勾选


def test_set_task_done_and_isolation(db, seeded):
    plan = _make_plan(db, seeded.stu_a.id, [_task()])
    task = db.query(PlanTask).filter(PlanTask.plan_id == plan.id).one()

    done = study_plan_service.set_task_done(db, seeded.stu_a.id, task.id, True)
    assert done.done is True
    assert done.course_name == "数据库原理"
    assert db.query(PlanTask).filter(PlanTask.id == task.id).one().done is True

    undone = study_plan_service.set_task_done(db, seeded.stu_a.id, task.id, False)
    assert undone.done is False

    # 重复设置相同状态保持幂等
    again = study_plan_service.set_task_done(db, seeded.stu_a.id, task.id, False)
    assert again.done is False

    with pytest.raises(BusinessException, match="学习计划任务不存在"):
        study_plan_service.set_task_done(db, seeded.stu_b.id, task.id, True)
    with pytest.raises(BusinessException, match="学习计划任务不存在"):
        study_plan_service.set_task_done(db, seeded.stu_a.id, 9999, True)


async def test_task_toggle_api(client, db, seeded):
    plan = _make_plan(db, seeded.stu_a.id, [_task()])
    task = db.query(PlanTask).filter(PlanTask.plan_id == plan.id).one()

    resp = await client.patch(
        f"/api/study-plans/tasks/{task.id}",
        headers=seeded.aaa_headers,
        json={"done": True},
    )
    data = resp.json()["data"]
    assert data["done"] is True
    assert data["title"] == "复习事务隔离级别"
    assert data["course_name"] == "数据库原理"

    other = await client.patch(
        f"/api/study-plans/tasks/{task.id}",
        headers=seeded.bbb_headers,
        json={"done": True},
    )
    assert other.json()["message"] == "学习计划任务不存在"

    missing = await client.patch(
        "/api/study-plans/tasks/9999",
        headers=seeded.aaa_headers,
        json={"done": True},
    )
    assert missing.json()["message"] == "学习计划任务不存在"


# ---------------------------------------------------------------- 本周完成率


def test_weekly_stats_counts_and_distribution(db, seeded):
    user_id = seeded.stu_a.id
    _make_plan(
        db,
        user_id,
        [
            _task(day="2026-12-15", course="数据库原理", title="复习事务", duration=60),
            _task(day="2026-12-16", course="数据结构", title="做习题", duration=40),
            _task(day="2026-12-17", course="数据库原理", title="复习索引", duration=30),
            _task(day="2026-12-17", course=None, title="整理笔记", duration=20),
            # 下周的任务不计入本周
            _task(day="2026-12-21", course="数据库原理", title="预习下周内容", duration=50),
        ],
        turn_id="e" * 32,
    )
    tasks = (
        db.query(PlanTask)
        .filter(PlanTask.user_id == user_id)
        .order_by(PlanTask.task_date.asc(), PlanTask.id.asc())
        .all()
    )
    # 完成 12-15 的两个？这里分别勾选 12-15 数据库原理（60 分钟）与 12-17 整理笔记（20 分钟）
    study_plan_service.set_task_done(db, user_id, tasks[0].id, True)
    notes = next(task for task in tasks if task.title == "整理笔记")
    study_plan_service.set_task_done(db, user_id, notes.id, True)

    stats = study_plan_service.weekly_stats(db, user_id, date(2026, 12, 17))
    assert stats.week_start == date(2026, 12, 14)
    assert stats.week_end == date(2026, 12, 20)
    assert stats.total == 4
    assert stats.done == 2
    assert stats.completion_rate == 50.0
    assert stats.total_minutes == 60 + 40 + 30 + 20
    assert stats.done_minutes == 60 + 20
    assert len(stats.by_day) == 7
    by_day = {item.date: item for item in stats.by_day}
    assert by_day[date(2026, 12, 14)].total == 0
    assert by_day[date(2026, 12, 14)].completion_rate == 0.0
    assert by_day[date(2026, 12, 15)].weekday_label == "周二"
    assert by_day[date(2026, 12, 15)].total == 1
    assert by_day[date(2026, 12, 15)].done == 1
    assert by_day[date(2026, 12, 15)].completion_rate == 100.0
    assert by_day[date(2026, 12, 16)].done == 0
    assert by_day[date(2026, 12, 17)].total == 2
    assert by_day[date(2026, 12, 17)].done == 1
    assert by_day[date(2026, 12, 17)].completion_rate == 50.0

    by_course = {(item.course_id, item.course_name): item for item in stats.by_course}
    assert by_course[(seeded.course_db.id, "数据库原理")].total == 2
    assert by_course[(seeded.course_db.id, "数据库原理")].done == 1
    assert by_course[(seeded.course_ds.id, "数据结构")].total == 1
    assert by_course[(seeded.course_ds.id, "数据结构")].done == 0
    assert by_course[(None, "未关联课程")].total == 1
    assert by_course[(None, "未关联课程")].done == 1

    # 其他学生没有任务，完成率为 0 且仍有完整的 7 天
    other = study_plan_service.weekly_stats(db, seeded.stu_b.id, date(2026, 12, 17))
    assert other.total == 0
    assert other.done == 0
    assert other.completion_rate == 0.0
    assert len(other.by_day) == 7
    assert other.by_course == []


async def test_weekly_stats_api(client, db, seeded):
    plan = _make_plan(
        db,
        seeded.stu_a.id,
        [
            _task(day="2026-12-16", course="数据库原理", title="复习事务", duration=60),
            _task(day="2026-12-17", course="数据库原理", title="复习索引", duration=30),
        ],
        turn_id="f" * 32,
    )
    task = db.query(PlanTask).filter(PlanTask.plan_id == plan.id).order_by(PlanTask.id.asc()).first()
    study_plan_service.set_task_done(db, seeded.stu_a.id, task.id, True)

    resp = await client.get(
        "/api/study-plans/weekly-stats",
        headers=seeded.aaa_headers,
        params={"date": "2026-12-17"},
    )
    data = resp.json()["data"]
    assert data["week_start"] == "2026-12-14"
    assert data["week_end"] == "2026-12-20"
    assert data["total"] == 2
    assert data["done"] == 1
    assert data["completion_rate"] == 50.0
    assert len(data["by_day"]) == 7
    assert data["by_course"][0]["course_name"] == "数据库原理"

    other = await client.get(
        "/api/study-plans/weekly-stats",
        headers=seeded.bbb_headers,
        params={"date": "2026-12-17"},
    )
    assert other.json()["data"]["total"] == 0
    assert other.json()["data"]["completion_rate"] == 0.0


async def test_weekly_stats_requires_login(client):
    resp = await client.get("/api/study-plans/weekly-stats")
    assert resp.status_code == 401
