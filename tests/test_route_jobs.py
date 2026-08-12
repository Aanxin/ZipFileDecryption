"""任务管理路由测试（列表 / 详情 / 启动 / 取消 / 重试）。

测试策略：
- conftest 的 `app` fixture 不注册 jobs 蓝图，每个测试内显式 register_blueprint 临时挂载。
- submit_crack_job 通过 monkeypatch 替换为 _FakeSubmitter，避免真正起线程跑破解。
- Job 通过 db 直接造，请求经 test client 触发路由。
"""

import pytest

from app import db
from app.models import Job
from app.routes.jobs import jobs_bp


# ---------- 辅助 ----------


def _create_job(filename="test.zip", strategy="brute", params=None,
                status="pending", workers=2):
    """在 db 中直接造一个 Job，返回 Job 实例（已 commit，含 id）。"""
    if params is None:
        params = {"charset": "abc", "min_len": 1, "max_len": 3}
    job = Job(
        filename=filename,
        file_path="/uploads/" + filename,
        format="zip",
        strategy=strategy,
        params=params,
        workers=workers,
        status=status,
    )
    db.session.add(job)
    db.session.commit()
    return job


class _FakeSubmitter:
    """替身 submit_crack_job：记录调用，不真正执行破解。"""

    def __init__(self):
        self.submit_calls = []

    def submit(self, job_id):
        self.submit_calls.append(job_id)


def _register(app):
    """在给定 app 上临时注册 jobs 蓝图。"""
    app.register_blueprint(jobs_bp)


def _redirect_id(location):
    """从重定向 Location（如 /jobs/5）解析末尾的 job_id 整数。"""
    return int(location.rstrip("/").rsplit("/", 1)[-1])


# ---------- GET /jobs ----------


def test_get_jobs_list_returns_200_with_filename(app, client):
    """GET /jobs 返回 200，响应体含 Job 的 filename。"""
    _register(app)
    _create_job(filename="archive.zip")

    response = client.get("/jobs")

    assert response.status_code == 200
    assert b"archive.zip" in response.data


# ---------- GET /jobs/<id> ----------


def test_get_job_detail_found(app, client):
    """存在的 Job → 200 且响应体含 filename。"""
    _register(app)
    job = _create_job(filename="detail.zip")

    response = client.get(f"/jobs/{job.id}")

    assert response.status_code == 200
    assert b"detail.zip" in response.data


def test_get_job_detail_not_found(app, client):
    """不存在的 Job → 404。"""
    _register(app)

    response = client.get("/jobs/9999")

    assert response.status_code == 404


# ---------- POST /jobs/<id>/start ----------


def test_start_job_calls_submit_crack_job(app, client, monkeypatch):
    """pending Job → 调 submit_crack_job(job_id)，302 重定向到 /jobs/<id>。"""
    _register(app)
    job = _create_job(status="pending")

    fake = _FakeSubmitter()
    monkeypatch.setattr("app.routes.jobs.submit_crack_job", fake.submit)

    response = client.post(f"/jobs/{job.id}/start")

    assert response.status_code == 302
    assert fake.submit_calls == [job.id]
    assert response.headers["Location"].rstrip("/").endswith(f"/jobs/{job.id}")


def test_start_job_already_running_does_not_submit(app, client, monkeypatch):
    """status 已是 running → 不重复启动，直接 302 重定向。"""
    _register(app)
    job = _create_job(status="running")

    fake = _FakeSubmitter()
    monkeypatch.setattr("app.routes.jobs.submit_crack_job", fake.submit)

    response = client.post(f"/jobs/{job.id}/start")

    assert response.status_code == 302
    assert fake.submit_calls == []
    assert response.headers["Location"].rstrip("/").endswith(f"/jobs/{job.id}")


def test_start_job_interrupted_calls_submit(app, client, monkeypatch):
    """status='interrupted' → 调 submit_crack_job(job_id) 触发继续，302 重定向。"""
    _register(app)
    job = _create_job(status="interrupted")

    fake = _FakeSubmitter()
    monkeypatch.setattr("app.routes.jobs.submit_crack_job", fake.submit)

    response = client.post(f"/jobs/{job.id}/start")

    assert response.status_code == 302
    assert fake.submit_calls == [job.id]
    assert response.headers["Location"].rstrip("/").endswith(f"/jobs/{job.id}")


def test_job_detail_renders_continue_button_for_interrupted(app, client):
    """status='interrupted' 的详情页应渲染「继续」按钮（而非「启动」）。"""
    _register(app)
    job = _create_job(status="interrupted")

    response = client.get(f"/jobs/{job.id}")

    assert response.status_code == 200
    assert "继续" in response.data.decode("utf-8")
    # 不应渲染「重试」按钮（interrupted 不属于 failed/cancelled）
    assert "重试" not in response.data.decode("utf-8")


def test_start_job_not_found(app, client):
    """不存在的 Job → 404。"""
    _register(app)

    response = client.post("/jobs/9999/start")

    assert response.status_code == 404


# ---------- POST /jobs/<id>/cancel ----------


def test_cancel_job_sets_db_cancelled_true(app, client):
    """cancel → Job.cancelled=True 写入 db，302 重定向到 /jobs/<id>。"""
    _register(app)
    job = _create_job(status="running")

    response = client.post(f"/jobs/{job.id}/cancel")

    assert response.status_code == 302
    assert response.headers["Location"].rstrip("/").endswith(f"/jobs/{job.id}")

    # 重新加载 Job 验证 cancelled 已写回
    db.session.expunge_all()
    loaded = db.session.get(Job, job.id)
    assert loaded.cancelled is True


def test_cancel_job_not_found(app, client):
    """不存在的 Job → 404。"""
    _register(app)

    response = client.post("/jobs/9999/cancel")

    assert response.status_code == 404


# ---------- POST /jobs/<id>/retry ----------


def test_retry_job_creates_new_pending(app, client):
    """retry → 复制关键字段创建新 pending Job，302 重定向到新 Job 详情页。"""
    _register(app)
    original = _create_job(
        filename="retry.zip",
        strategy="mask",
        params={"mask": "?d?d"},
        workers=3,
    )

    before = db.session.query(Job).count()

    response = client.post(f"/jobs/{original.id}/retry")

    assert response.status_code == 302

    after = db.session.query(Job).count()
    assert after == before + 1

    # 重定向到新 Job 的详情页
    new_id = _redirect_id(response.headers["Location"])
    assert new_id != original.id

    # 强制从数据库重新加载，验证新 Job 字段
    db.session.expunge_all()
    new_job = db.session.get(Job, new_id)
    assert new_job is not None
    assert new_job.status == "pending"
    assert new_job.strategy == "mask"
    assert new_job.params == {"mask": "?d?d"}
    assert new_job.filename == "retry.zip"
    assert new_job.format == "zip"
    assert new_job.workers == 3
    assert new_job.file_path == "/uploads/retry.zip"


def test_retry_job_not_found(app, client):
    """不存在的 Job → 404。"""
    _register(app)

    response = client.post("/jobs/9999/retry")

    assert response.status_code == 404
