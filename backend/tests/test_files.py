"""通用文件上传接口测试。"""

from app.api import files as files_api


async def test_upload_file_success(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(files_api, "UPLOAD_DIR", tmp_path)
    content = b"fake-image-bytes"

    resp = await client.post(
        "/api/files/upload",
        headers=seeded.aaa_headers,
        files={"file": ("头像.png", content, "image/png")},
    )
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert data["original_name"] == "头像.png"
    assert data["disk_name"].endswith(".png")
    assert data["size"] == len(content)
    assert data["url"] == f"/uploads/{data['disk_name']}"
    assert (tmp_path / data["disk_name"]).read_bytes() == content


async def test_upload_rejects_unsupported_extension(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(files_api, "UPLOAD_DIR", tmp_path)
    resp = await client.post(
        "/api/files/upload",
        headers=seeded.aaa_headers,
        files={"file": ("script.exe", b"mz", "application/octet-stream")},
    )
    assert "不自持的文件后缀" in resp.json()["message"]
    assert list(tmp_path.iterdir()) == []


async def test_upload_rejects_oversize_file(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(files_api, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(files_api, "MAX_FILE_SIZE", 5)
    resp = await client.post(
        "/api/files/upload",
        headers=seeded.aaa_headers,
        files={"file": ("big.png", b"123456", "image/png")},
    )
    assert "文件不能超过" in resp.json()["message"]
    assert list(tmp_path.iterdir()) == []


async def test_upload_requires_login(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(files_api, "UPLOAD_DIR", tmp_path)
    resp = await client.post(
        "/api/files/upload",
        files={"file": ("a.png", b"123", "image/png")},
    )
    assert resp.status_code == 401
