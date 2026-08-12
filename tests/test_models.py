"""T11 — 数据模型测试。

验证 Job / Setting 模型的持久化、默认值、JSON 序列化以及 Setting 辅助函数。
依赖 conftest 的 `app` fixture（在 app_context 内 db.create_all()）。
"""

from app import db
from app.models import Job, Setting, get_setting, set_setting


def test_job_persist_and_defaults(app):
    """Job 写入后重新查询，字段全部读回正确，默认值符合规约。"""
    job = Job(
        filename="t.zip",
        file_path="/uploads/t.zip",
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 1, "max_len": 3},
        workers=2,
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id  # commit 后立即取主键，避免后续 expunge 触发 detached load

    # 清掉 session 缓存，强制从数据库重新加载
    db.session.expunge_all()
    loaded = db.session.get(Job, job_id)

    assert loaded is not None
    assert loaded.filename == "t.zip"
    assert loaded.file_path == "/uploads/t.zip"
    assert loaded.format == "zip"
    assert loaded.strategy == "brute"
    assert loaded.params == {"charset": "abc", "min_len": 1, "max_len": 3}
    assert loaded.workers == 2
    # 默认值
    assert loaded.status == "pending"
    assert loaded.tried == 0
    assert loaded.created_at is not None
    # 未设置的可空字段
    assert loaded.password is None
    assert loaded.finished_at is None
    assert loaded.total is None
    assert loaded.error is None
    # cancelled 默认 False（R2：DB 取消标志）
    assert loaded.cancelled is False


def test_job_status_and_password(app):
    """status 改为 success 并写入 password 后应能正确读回。"""
    job = Job(
        filename="t.zip",
        file_path="/uploads/t.zip",
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 1, "max_len": 3},
        workers=2,
    )
    db.session.add(job)
    db.session.commit()

    job.status = "success"
    job.password = "abc"
    db.session.commit()
    job_id = job.id

    db.session.expunge_all()
    loaded = db.session.get(Job, job_id)
    assert loaded.status == "success"
    assert loaded.password == "abc"


def test_job_total_can_be_none(app):
    """创建 Job 时不传 total，读回应为 None。"""
    job = Job(
        filename="t.zip",
        file_path="/uploads/t.zip",
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 1, "max_len": 3},
        workers=2,
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    db.session.expunge_all()
    loaded = db.session.get(Job, job_id)
    assert loaded.total is None


def test_job_cancelled_can_be_set_true(app):
    """R2：cancelled 可被设置为 True 并持久化（取消信号走 DB）。"""
    job = Job(
        filename="t.zip",
        file_path="/uploads/t.zip",
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 1, "max_len": 3},
        workers=2,
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    job.cancelled = True
    db.session.commit()

    db.session.expunge_all()
    loaded = db.session.get(Job, job_id)
    assert loaded.cancelled is True


def test_job_params_nested_json(app):
    """params 支持嵌套 dict，读回结构完整。"""
    nested = {"mask": "?d?d", "extra": {"x": 1, "y": [1, 2, 3]}}
    job = Job(
        filename="m.zip",
        file_path="/uploads/m.zip",
        format="zip",
        strategy="mask",
        params=nested,
        workers=4,
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    db.session.expunge_all()
    loaded = db.session.get(Job, job_id)
    assert loaded.params == nested
    assert loaded.params["extra"]["x"] == 1
    assert loaded.params["extra"]["y"] == [1, 2, 3]


def test_setting_read_write(app):
    """Setting 可持久化并按 key 查询。"""
    s = Setting(key="default_workers", value="4")
    db.session.add(s)
    db.session.commit()

    db.session.expunge_all()
    loaded = db.session.get(Setting, "default_workers")
    assert loaded is not None
    assert loaded.value == "4"


def test_get_setting_returns_default_when_missing(app):
    """未设置的 key 应返回传入的 default。"""
    assert get_setting("not_exists") is None
    assert get_setting("not_exists", default="fallback") == "fallback"


def test_set_and_get_setting(app):
    """set_setting 应能写入，get_setting 应能读出。"""
    set_setting("default_charset", "0123456789")
    assert get_setting("default_charset") == "0123456789"


def test_set_setting_upsert_overrides(app):
    """set_setting 对已存在的 key 执行 upsert，覆盖旧值。"""
    set_setting("default_workers", "4")
    assert get_setting("default_workers") == "4"

    # 再次写入应覆盖而非报错或产生重复行
    set_setting("default_workers", "8")
    assert get_setting("default_workers") == "8"

    # 表中仅一行该 key
    assert db.session.query(Setting).filter_by(key="default_workers").count() == 1
