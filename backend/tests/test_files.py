"""通用文件上传接口测试。"""

import io

import pytest
from fastapi import UploadFile

from app.api import files as files_api
from app.common.exceptions import BusinessException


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
    assert "不支持的文件后缀" in resp.json()["message"]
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


def test_upload_with_unknown_size_measures_and_returns_actual_size(
    seeded, tmp_path, monkeypatch
):
    """file.size 为 None 时用 seek 量真实大小，并返回实际写入的字节数。"""
    monkeypatch.setattr(files_api, "UPLOAD_DIR", tmp_path)
    upload = UploadFile(file=io.BytesIO(b"abcdef"), filename="头像.png", size=None)
    assert upload.size is None

    resp = files_api.upload(file=upload, current_user=seeded.stu_a)
    assert resp.code == 200
    assert resp.data.size == 6
    assert (tmp_path / resp.data.disk_name).read_bytes() == b"abcdef"


def test_upload_with_unknown_size_rejects_oversize(seeded, tmp_path, monkeypatch):
    """size 为 None 且实际内容超限：seek 量出大小后直接拒绝，不落盘。"""
    monkeypatch.setattr(files_api, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(files_api, "MAX_FILE_SIZE", 5)
    upload = UploadFile(file=io.BytesIO(b"123456"), filename="big.png", size=None)

    with pytest.raises(BusinessException, match="文件不能超过"):
        files_api.upload(file=upload, current_user=seeded.stu_a)
    assert list(tmp_path.iterdir()) == []


def test_upload_stream_larger_than_declared_size_rejected(
    seeded, tmp_path, monkeypatch
):
    """声明的 size 偏小但实际内容超限：写盘时实时累计大小并中止、清理半成品。"""
    monkeypatch.setattr(files_api, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(files_api, "MAX_FILE_SIZE", 5)
    upload = UploadFile(file=io.BytesIO(b"123456"), filename="liar.png", size=1)

    with pytest.raises(BusinessException, match="文件不能超过"):
        files_api.upload(file=upload, current_user=seeded.stu_a)
    assert list(tmp_path.iterdir()) == []
