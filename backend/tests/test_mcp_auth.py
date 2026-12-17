"""MCP 鉴权测试：从 Authorization 解析并校验用户身份。"""

import pytest

from app.common.exceptions import BusinessException
from app.dependencies.mcp_auth import user_id_form_authorization
from app.utils.jwt import create_access_token


def test_missing_authorization_rejected():
    with pytest.raises(BusinessException) as exc:
        user_id_form_authorization(None)
    assert exc.value.code == 401
    assert "缺少 Authorization" in exc.value.message


def test_invalid_token_rejected(seeded):
    with pytest.raises(BusinessException) as exc:
        user_id_form_authorization("Bearer not-a-jwt")
    assert exc.value.code == 401


def test_empty_bearer_token_rejected(seeded):
    with pytest.raises(BusinessException) as exc:
        user_id_form_authorization("Bearer    ")
    assert exc.value.code == 401
    assert "缺少登录凭证" in exc.value.message


def test_valid_token_returns_user_id(seeded):
    token = create_access_token(seeded.stu_a.id)
    assert user_id_form_authorization(f"Bearer {token}") == seeded.stu_a.id
    # 不带 Bearer 前缀的裸 token 也兼容
    assert user_id_form_authorization(token) == seeded.stu_a.id


def test_disabled_user_rejected(seeded, db):
    token = create_access_token(seeded.stu_a.id)
    seeded.stu_a.status = 0
    db.commit()
    with pytest.raises(BusinessException) as exc:
        user_id_form_authorization(f"Bearer {token}")
    assert "用户已被禁用" in exc.value.message
