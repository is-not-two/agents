"""社区附件的内容校验：帖子附件与私有协作附件共用同一套准入规则。

只做纯逻辑判断，不依赖框架与数据库；非法输入抛 `UploadRejected`，
由路由层翻译成 HTTP 状态与中文文案。规则与历史实现保持等价：
文件名去空格后 1..150、无控制字符与路径分隔符；扩展名白名单；
base64 严格解码；1..1048576 字节；魔数/结构必须与扩展名一致。
"""

from __future__ import annotations

import base64
import binascii
import io
import zipfile

MAX_BYTES = 1048576

MEDIA_TYPES: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "pdf": "application/pdf",
    "txt": "text/plain",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class UploadRejected(ValueError):
    """校验失败：携带应当返回给调用方的状态码与中文说明。"""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message

    def __str__(self) -> str:  # pragma: no cover - 仅用于日志可读性
        return f"{self.status} {self.message}"


def _structure_matches(ext: str, blob: bytes) -> bool:
    """扩展名与内容结构一致才放行；未知结构一律拒绝。"""
    if ext == "txt":
        try:
            return all(ch.isprintable() or ch in "\r\n\t" for ch in blob.decode("utf-8-sig"))
        except UnicodeDecodeError:
            return False
    if ext == "pdf":
        return blob.startswith(b"%PDF-") and b"%%EOF" in blob[-1024:]
    if ext == "png":
        return blob.startswith(b"\x89PNG\r\n\x1a\n") and blob[12:16] == b"IHDR"
    if ext in {"jpg", "jpeg"}:
        return blob.startswith(b"\xff\xd8\xff") and blob.endswith(b"\xff\xd9")
    if ext in {"docx", "xlsx"}:
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as package:
                entries = package.infolist()
                names = {f.filename for f in entries}
                main = "word/document.xml" if ext == "docx" else "xl/workbook.xml"
                return (len(entries) <= 1024 and len(names) == len(entries)
                        and sum(f.file_size for f in entries) <= 16 * 1024 * 1024
                        and {"[Content_Types].xml", main} <= names
                        and not any(f.flag_bits & 1 or f.filename.lower().endswith("vbaproject.bin")
                                    for f in entries))
        except (zipfile.BadZipFile, ValueError):
            return False
    return False


def validate_upload(filename: str, content_b64: str) -> tuple[str, str, bytes]:
    """校验并返回 (name, media_type, blob)；不合法抛 `UploadRejected`。"""
    name = (filename or "").strip()
    if not name or any(ord(ch) < 32 or ch in "/\\" for ch in name) or len(name) > 150:
        raise UploadRejected(422, "文件名无效")
    ext = name.rpartition(".")[2].lower()
    mime = MEDIA_TYPES.get(ext)
    if not mime:
        raise UploadRejected(415, "文件类型不支持")
    try:
        blob = base64.b64decode(content_b64, validate=True)
    except (ValueError, binascii.Error, TypeError):
        raise UploadRejected(422, "附件编码无效") from None
    if not 1 <= len(blob) <= MAX_BYTES:
        raise UploadRejected(413, "每个附件上限为 1 MiB")
    if not _structure_matches(ext, blob):
        raise UploadRejected(415, "附件内容与格式不匹配，或超过文档结构限制")
    return name, mime, blob
