"""鉴权与角色权限测试：登录、注册、401/403 边界。"""


async def test_login_success_returns_token_and_user(client, seeded):
    resp = await client.post(
        "/api/auth/login", json={"username": "aaa", "password": "123456"}
    )
    body = resp.json()
    assert resp.status_code == 200
    assert body["code"] == 200
    data = body["data"]
    assert data["token"]
    assert data["user"]["username"] == "aaa"
    assert data["user"]["role"] == "student"


async def test_login_wrong_password_rejected(client, seeded):
    resp = await client.post(
        "/api/auth/login", json={"username": "aaa", "password": "wrong-password"}
    )
    body = resp.json()
    assert resp.status_code == 200
    assert body["code"] != 200
    assert body["message"] == "账号或密码错误"


async def test_login_unknown_user_rejected(client, seeded):
    resp = await client.post(
        "/api/auth/login", json={"username": "nobody", "password": "123456"}
    )
    assert resp.json()["message"] == "账号或密码错误"


async def test_login_disabled_user_rejected(client, seeded, db):
    seeded.stu_a.status = 0
    db.commit()
    resp = await client.post(
        "/api/auth/login", json={"username": "aaa", "password": "123456"}
    )
    assert resp.json()["message"] == "账号被禁用"


async def test_protected_route_without_token_returns_401(client, seeded):
    resp = await client.get("/api/user/me")
    assert resp.status_code == 401
    assert resp.json()["code"] == 401


async def test_protected_route_with_invalid_token_returns_401(client, seeded):
    resp = await client.get(
        "/api/user/me", headers={"Authorization": "Bearer broken.token.value"}
    )
    assert resp.status_code == 401


async def test_student_cannot_access_admin_document_api(client, seeded):
    resp = await client.get("/api/documents", headers=seeded.aaa_headers)
    # 项目统一约定：业务错误返回 HTTP 200，具体错误码在 body.code 中
    assert resp.status_code == 200
    assert resp.json()["code"] == 403
    assert resp.json()["message"] == "无权限访问"


async def test_student_cannot_upload_documents(client, seeded):
    resp = await client.post(
        "/api/documents",
        headers=seeded.aaa_headers,
        files=[("files", ("note.md", b"# demo", "text/markdown"))],
    )
    assert resp.json()["code"] == 403


async def test_register_then_login(client, seeded):
    registered = await client.post(
        "/api/auth/register",
        json={"username": "newstu", "password": "pw123456", "name": "新同学"},
    )
    assert registered.json()["code"] == 200

    login = await client.post(
        "/api/auth/login", json={"username": "newstu", "password": "pw123456"}
    )
    body = login.json()
    assert body["code"] == 200
    assert body["data"]["user"]["name"] == "新同学"
    assert body["data"]["user"]["role"] == "student"


async def test_register_duplicate_username_rejected(client, seeded):
    resp = await client.post(
        "/api/auth/register", json={"username": "aaa", "password": "whatever"}
    )
    assert resp.json()["message"] == "账号已存在"


async def test_oauth2_token_endpoint_returns_access_token(client, seeded):
    resp = await client.post(
        "/api/auth/token", data={"username": "aaa", "password": "123456"}
    )
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]


async def test_oauth2_token_endpoint_invalid_grant(client, seeded):
    resp = await client.post(
        "/api/auth/token", data={"username": "aaa", "password": "bad"}
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"
