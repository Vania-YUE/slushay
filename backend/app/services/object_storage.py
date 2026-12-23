"""S3-compatible storage with a DB-relative local fallback."""
import os
import shutil
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from typing import Any, Protocol
from urllib.parse import urlsplit

from app.db import get_db_path


class ObjectStorage(Protocol):
    backend_name: str

    def put_file(self, key: str, local_path: Path | str, content_type: str = "application/octet-stream") -> dict[str, Any]: ...
    def presign_get(self, key: str, expires_sec: int | None = None) -> str | None: ...
    def delete_object(self, key: str) -> bool: ...
    def head_object(self, key: str) -> dict[str, Any] | None: ...
    def resolve_local_path(self, key: str) -> Path | None: ...


def _env(name: str, default: str = "") -> str:
    return os.getenv("SLUSHAY_S3_" + name, "").strip() or default


def is_s3_configured() -> bool:
    return all(_env(k) for k in ("ENDPOINT", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY"))


def get_presign_ttl_sec() -> int:
    try:
        ttl = int(_env("PRESIGN_TTL_SEC"))
    except ValueError:
        return 7200
    return ttl if 0 < ttl <= 604800 else 7200


def _key(key: str) -> str:
    if (not key or ".." in key or any(c in key for c in "\\:\0")
            or any(not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                   for part in key.split("/"))):
        raise ValueError("无效的对象键")
    return key


class LocalDiskObjectStorage:
    backend_name = "local"

    def __init__(self):
        self.root = get_db_path().parent / "local_s3"

    def _path(self, key: str) -> Path:
        path = self.root / _key(key)
        if not path.resolve().is_relative_to(self.root.resolve()) or path.is_symlink():
            raise ValueError("对象路径越界")
        return path

    def put_file(self, key, local_path, content_type="application/octet-stream"):
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temp_path = Path(tmp.name)
        try:
            shutil.copyfile(local_path, temp_path)
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)
        return {"key": key, "size": path.stat().st_size, "content_type": content_type}

    def presign_get(self, key, expires_sec=None):
        _key(key)
        return None

    def resolve_local_path(self, key):
        path = self._path(key)
        return path.resolve() if path.is_file() else None

    def head_object(self, key):
        path = self.resolve_local_path(key)
        return {"ContentLength": path.stat().st_size} if path else None

    def delete_object(self, key):
        path = self.resolve_local_path(key)
        if path:
            path.unlink()
        return bool(path)


class S3ObjectStorage:
    backend_name = "s3"

    def __init__(self):
        import boto3
        from botocore.config import Config

        style = _env("ADDRESSING_STYLE", "auto")
        endpoint = _env("ENDPOINT")
        if style not in {"auto", "virtual", "path"} or urlsplit(endpoint).scheme != "https":
            raise ValueError("请检查 S3 HTTPS 地址和寻址方式")
        self.bucket = _env("BUCKET")
        self.client = boto3.client(
            "s3", endpoint_url=endpoint, region_name=_env("REGION", "auto"),
            aws_access_key_id=_env("ACCESS_KEY_ID"), aws_secret_access_key=_env("SECRET_ACCESS_KEY"),
            config=Config(signature_version="s3v4", s3={"addressing_style": style}),
        )

    def put_file(self, key, local_path, content_type="application/octet-stream"):
        self.client.upload_file(str(local_path), self.bucket, _key(key), ExtraArgs={"ContentType": content_type})
        return {"key": key, "size": Path(local_path).stat().st_size, "content_type": content_type}

    def presign_get(self, key, expires_sec=None):
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": _key(key)},
            ExpiresIn=get_presign_ttl_sec() if expires_sec is None else expires_sec,
        )

    def head_object(self, key):
        from botocore.exceptions import ClientError

        try:
            return self.client.head_object(Bucket=self.bucket, Key=_key(key))
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise

    def delete_object(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=_key(key))
        return True

    def resolve_local_path(self, key):
        _key(key)
        return None


def get_storage() -> ObjectStorage:
    return S3ObjectStorage() if is_s3_configured() else LocalDiskObjectStorage()
