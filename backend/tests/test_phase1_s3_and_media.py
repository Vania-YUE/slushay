from pathlib import Path
import runpy
import sqlite3
from unittest.mock import Mock

import boto3
import pytest

from app.services import object_storage as storage


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "test.db"))
    for option in ("ENDPOINT", "REGION", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY",
                   "PRESIGN_TTL_SEC", "ADDRESSING_STYLE"):
        monkeypatch.delenv("SLUSHAY_S3_" + option, raising=False)


@pytest.mark.parametrize("host,style,region", [
    ("tenant.r2.cloudflarestorage.com", "auto", "auto"),
    ("cos.ap-shanghai.myqcloud.com", "virtual", "ap-shanghai"),
    ("oss-cn-shanghai.aliyuncs.com", "path", "cn-shanghai"),
])
def test_s3(host, style, region, monkeypatch, tmp_path):
    client = Mock()
    client.return_value.generate_presigned_url.return_value = "https://signed.example/test"
    monkeypatch.setattr(boto3, "client", client)
    for k, v in {"ENDPOINT": "https://" + host, "BUCKET": "demo", "ACCESS_KEY_ID": "id",
                 "SECRET_ACCESS_KEY": "test", "ADDRESSING_STYLE": style}.items():
        monkeypatch.setenv("SLUSHAY_S3_" + k, v)
    if region != "auto":
        monkeypatch.setenv("SLUSHAY_S3_REGION", region)
    store = storage.get_storage()
    config = client.call_args.kwargs
    assert config["region_name"] == region and config["endpoint_url"] == "https://" + host
    assert config["config"].s3["addressing_style"] == style
    assert config["config"].signature_version == "s3v4"
    key = "a/clip.mp3"
    path = tmp_path / "a"
    path.write_bytes(b"audio")
    store.put_file(key, path, "audio/mpeg")
    client.return_value.upload_file.assert_called_once_with(str(path), "demo", key, ExtraArgs={"ContentType": "audio/mpeg"})
    assert store.resolve_local_path(key) is None
    for explicit, expected in [(None, 7200), (30, 30), (None, 900)]:
        assert store.presign_get(key, explicit).startswith("https://")
        client.return_value.generate_presigned_url.assert_called_with(
            "get_object", Params={"Bucket": "demo", "Key": key}, ExpiresIn=expected)
        monkeypatch.setenv("SLUSHAY_S3_PRESIGN_TTL_SEC", "900")
    with pytest.raises(ValueError):
        store.presign_get("../bad")


def test_local_crud_and_traversal(tmp_path):
    store = storage.get_storage()
    src = tmp_path / "sample"
    src.write_bytes(b"1234")
    key = "catalog/a.wav"
    assert store.backend_name == "local" and store.presign_get(key) is None
    store.put_file(key, src)
    assert store.head_object(key)["ContentLength"] == 4
    assert store.resolve_local_path(key) == tmp_path / "local_s3" / key
    assert store.resolve_local_path(key).read_bytes() == b"1234"
    assert store.delete_object(key)
    assert store.resolve_local_path(key) is None and store.head_object(key) is None
    for bad in ("", "../a", "a/../b", "a..b", "/a", "C:/x", "D:x", "a\0b", r"\share\a", r"a\..\b"):
        for operation in (store.delete_object, store.resolve_local_path, store.presign_get, store.head_object):
            with pytest.raises(ValueError):
                operation(bad)
        with pytest.raises(ValueError):
            store.put_file(bad, src)


def test_hot_backup_while_wal_open(tmp_path):
    backup = runpy.run_path(str(Path(__file__).resolve().parents[2] / "deploy/scripts/hot_backup.py"))
    source = tmp_path / "live.db"
    db = sqlite3.connect(source)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE marker(value)")
        db.execute("INSERT INTO marker VALUES(42)")
        db.commit()
        db.execute("INSERT INTO marker VALUES(99)")
        result = backup["hot_backup_sqlite"](source, compress=False)
        assert result["integrity"] == "ok"
        copy = sqlite3.connect(result["backup_path"])
        try:
            assert copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert copy.execute("SELECT * FROM marker").fetchall() == [(42,)]
        finally:
            copy.close()
    finally:
        db.close()
