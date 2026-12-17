import os
import time
from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, File, UploadFile

from app.common.exceptions import BusinessException
from app.common.response import Response
from app.config import ALLOWED_EXTENSIONS, MAX_FILE_SIZE, UPLOAD_DIR
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.file import FileResponse

router = APIRouter(prefix="/files", tags=["文件管理"])

# 分块读写大小：避免一次性把大文件读进内存
CHUNK_SIZE = 1024 * 1024


def _upload_size(file: UploadFile) -> int:
    """file.size 可能为空（流式上传等场景），此时用 seek 量出真实大小。"""
    if file.size is not None:
        return file.size
    file.file.seek(0, os.SEEK_END)
    size = file.file.tell()
    file.file.seek(0)
    return size


def _save_file(file: UploadFile, save_path: Path) -> int:
    """分块写盘并实时累计大小：超过上限立即中止并清理，不信任头部声明的大小。"""
    written = 0
    try:
        with open(save_path, "wb") as target:
            while True:
                chunk = file.file.read(CHUNK_SIZE)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_FILE_SIZE:
                    raise BusinessException(
                        message=f"文件不能超过 {MAX_FILE_SIZE // 1024 // 1024}MB"
                    )
                target.write(chunk)
    except Exception:
        save_path.unlink(missing_ok=True)
        raise
    return written


@router.post("/upload")
def upload(
    file: UploadFile = File(...), current_user: User = Depends(get_current_user)
):
    """文件上传的接口"""
    if not file.filename:
        raise BusinessException(message="文件名不能为空")

    # 原始的文件名  用户头像.jpg
    original_name = os.path.basename(file.filename)
    # 文件后缀 .jpg
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise BusinessException(message=f"不支持的文件后缀：{ext}")

    # 文件大小校验：file.size 为 None 时用 seek 量出真实大小，避免绕过上限
    if _upload_size(file) > MAX_FILE_SIZE:
        raise BusinessException(
            message=f"文件不能超过 {MAX_FILE_SIZE // 1024 // 1024}MB"
        )

    # 设置唯一的文件名称   199323213213_ddadaqwerq.jpg
    disk_name = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}"
    # 文件存储的实际路径
    save_path = UPLOAD_DIR / disk_name

    # 流式写文件，返回实际写入的字节数
    size = _save_file(file, save_path)

    return Response.success(
        data=FileResponse(
            original_name=original_name,
            disk_name=disk_name,
            size=size,
            url=f"/uploads/{disk_name}",
        )
    )
