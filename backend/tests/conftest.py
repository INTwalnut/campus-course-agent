"""pytest 公共夹具：SQLite 内存库、ASGI 测试客户端与种子数据。

环境变量必须在导入 app 之前设置，否则 Settings 会读取本地 backend/.env 的
真实配置（MySQL、真实密钥）。因此加载 app 的 import 都放在顶部 os.environ 之后。
"""

import os

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["JWT_SECRET_KEY"] = "unit-test-secret-key-not-for-production"
os.environ["JWT_EXPIRE_HOURS"] = "24"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_BASE_URL"] = "http://llm.test/v1"
os.environ["LLM_MODEL_NAME"] = "test-chat-model"
os.environ["EMBEDDING_API_KEY"] = ""
os.environ["EMBEDDING_BASE_URL"] = "http://embedding.test/v1"
os.environ["EMBEDDING_MODEL"] = "test-embedding-model"
os.environ["CHROMA_HOST"] = "127.0.0.1"
os.environ["CHROMA_PORT"] = "8002"
os.environ["MCP_HOST"] = "127.0.0.1"
os.environ["MCP_PORT"] = "8001"
# 固定学期起点，保证测试里 2026-12-15（周二）落在第 16 个教学周
os.environ["SEMESTER_START_DATE"] = "2026-08-31"

from types import SimpleNamespace

import httpx
import pytest

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.course import Course
from app.models.course_class import CourseClass, StudentCourseClass
from app.models.study_plan import StudyPlan
from app.models.user import User
from app.utils.jwt import create_access_token
from app.utils.password import hash_password
from tests.helpers import auth_header

TEST_PASSWORD = "123456"
# bcrypt 哈希较慢：整个测试会话只算一次，种子用户复用同一个哈希
TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)


@pytest.fixture(autouse=True)
def reset_database():
    """每个用例都从空库开始（SQLite 内存库 drop_all + create_all）。"""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
async def client():
    """用 httpx.ASGITransport 直连 FastAPI 应用，不经过真实端口。"""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as test_client:
        yield test_client


@pytest.fixture
def db():
    """直接操作测试库的会话（用例手工造数据或断言库内状态时使用）。"""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def seeded(db):
    """管理员 1 名、学生 2 名、课程 2 门，各有一个教学班（选课关系）与一条学习计划。

    学期起点固定为 2026-08-31：
    - 2026-12-15（周二，第 16 周）：小白上「数据库原理」第 1-2 节；
    - 2026-12-16（周三，第 16 周）：小黑上「数据结构」第 3-4 节。
    返回的是 SimpleNamespace，包含 ORM 对象、ID 与已签好的 Bearer 请求头。
    """
    admin = User(
        username="admin",
        password=TEST_PASSWORD_HASH,
        name="管理员",
        role="admin",
        status=1,
    )
    stu_a = User(
        username="aaa",
        password=TEST_PASSWORD_HASH,
        name="小白",
        role="student",
        status=1,
    )
    stu_b = User(
        username="bbb",
        password=TEST_PASSWORD_HASH,
        name="小黑",
        role="student",
        status=1,
    )
    db.add_all([admin, stu_a, stu_b])

    course_db = Course(
        name="数据库原理", code="CS101", description="事务与索引", status=1
    )
    course_ds = Course(
        name="数据结构", code="CS102", description="树与图", status=1
    )
    db.add_all([course_db, course_ds])
    db.commit()
    for row in (admin, stu_a, stu_b, course_db, course_ds):
        db.refresh(row)

    class_a = CourseClass(
        course_id=course_db.id,
        teacher="张老师",
        weekday=2,
        start_period=1,
        end_period=2,
        start_week=1,
        end_week=20,
        location="实验楼A301",
    )
    class_b = CourseClass(
        course_id=course_ds.id,
        teacher="李老师",
        weekday=3,
        start_period=3,
        end_period=4,
        start_week=1,
        end_week=20,
        location="教学楼B205",
    )
    db.add_all([class_a, class_b])
    db.commit()
    for row in (class_a, class_b):
        db.refresh(row)

    enroll_a = StudentCourseClass(user_id=stu_a.id, class_id=class_a.id)
    enroll_b = StudentCourseClass(user_id=stu_b.id, class_id=class_b.id)
    plan_b = StudyPlan(user_id=stu_b.id, content="小黑的私有学习计划")
    db.add_all([enroll_a, enroll_b, plan_b])
    db.commit()
    for row in (enroll_a, enroll_b, plan_b):
        db.refresh(row)

    return SimpleNamespace(
        admin=admin,
        stu_a=stu_a,
        stu_b=stu_b,
        course_db=course_db,
        course_ds=course_ds,
        class_a=class_a,
        class_b=class_b,
        enroll_a=enroll_a,
        enroll_b=enroll_b,
        plan_b=plan_b,
        admin_headers=auth_header(create_access_token(admin.id)),
        aaa_headers=auth_header(create_access_token(stu_a.id)),
        bbb_headers=auth_header(create_access_token(stu_b.id)),
    )
