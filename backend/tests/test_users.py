"""用户资料、改密与管理员用户管理测试。"""


async def test_get_me_returns_current_user(client, seeded):
    resp = await client.get("/api/user/me", headers=seeded.aaa_headers)
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["username"] == "aaa"
    assert body["data"]["role"] == "student"


async def test_update_me_cannot_change_role_or_status(client, seeded):
    resp = await client.put(
        "/api/user/me",
        headers=seeded.aaa_headers,
        json={"name": "小白改名", "role": "admin", "status": 0},
    )
    data = resp.json()["data"]
    assert data["name"] == "小白改名"
    assert data["role"] == "student"
    assert data["status"] == 1


async def test_update_password_wrong_old_password_rejected(client, seeded):
    resp = await client.put(
        "/api/user/password",
        headers=seeded.aaa_headers,
        json={"old_password": "wrong", "new_password": "new-password"},
    )
    assert resp.json()["message"] == "原密码错误"


async def test_update_password_same_as_old_rejected(client, seeded):
    resp = await client.put(
        "/api/user/password",
        headers=seeded.aaa_headers,
        json={"old_password": "123456", "new_password": "123456"},
    )
    assert resp.json()["message"] == "新密码不能跟原密码相同"


async def test_update_password_then_login(client, seeded):
    changed = await client.put(
        "/api/user/password",
        headers=seeded.aaa_headers,
        json={"old_password": "123456", "new_password": "654321"},
    )
    assert changed.json()["code"] == 200

    old_login = await client.post(
        "/api/auth/login", json={"username": "aaa", "password": "123456"}
    )
    assert old_login.json()["code"] != 200

    new_login = await client.post(
        "/api/auth/login", json={"username": "aaa", "password": "654321"}
    )
    assert new_login.json()["code"] == 200


async def test_admin_user_list_and_keyword_search(client, seeded):
    resp = await client.get("/api/user/list", headers=seeded.admin_headers)
    data = resp.json()["data"]
    assert data["total"] == 3
    assert len(data["list"]) == 3

    filtered = await client.get(
        "/api/user/list", headers=seeded.admin_headers, params={"keywords": "aaa"}
    )
    assert filtered.json()["data"]["total"] == 1
    assert filtered.json()["data"]["list"][0]["username"] == "aaa"


async def test_admin_create_and_disable_user(client, seeded):
    created = await client.post(
        "/api/user",
        headers=seeded.admin_headers,
        json={"username": "tmp_user", "password": "pw", "name": "临时用户"},
    )
    assert created.json()["code"] == 200
    new_id = created.json()["data"]["id"]

    duplicate = await client.post(
        "/api/user", headers=seeded.admin_headers, json={"username": "tmp_user"}
    )
    assert duplicate.json()["message"] == "账号已存在"

    updated = await client.put(
        f"/api/user/{new_id}", headers=seeded.admin_headers, json={"status": 0}
    )
    assert updated.json()["data"]["status"] == 0

    login = await client.post(
        "/api/auth/login", json={"username": "tmp_user", "password": "pw"}
    )
    assert login.json()["code"] != 200
    assert "禁用" in login.json()["message"]


async def test_admin_cannot_delete_self(client, seeded):
    resp = await client.delete(
        f"/api/user/{seeded.admin.id}", headers=seeded.admin_headers
    )
    assert resp.json()["message"] == "不能删除当前登录的账号"


async def test_admin_update_missing_user_rejected(client, seeded):
    resp = await client.put(
        "/api/user/99999", headers=seeded.admin_headers, json={"name": "x"}
    )
    assert resp.json()["message"] == "用户不存在"


async def test_admin_delete_user_invalidates_old_token(client, seeded):
    resp = await client.delete(
        f"/api/user/{seeded.stu_a.id}", headers=seeded.admin_headers
    )
    assert resp.json()["code"] == 200

    # 用户已删除，旧 token 再访问应判定登录失效
    me = await client.get("/api/user/me", headers=seeded.aaa_headers)
    assert me.status_code == 401


async def test_student_cannot_list_users(client, seeded):
    resp = await client.get("/api/user/list", headers=seeded.aaa_headers)
    assert resp.json()["code"] == 403
