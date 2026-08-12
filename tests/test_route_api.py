"""进度轮询 JSON API 测试。

验证 GET /api/jobs/<int:job_id>：
- Job 不存在 → 404 + JSON {"error": ...}
- Job 存在 status=pending → 200，JSON 含 id/status/filename，status=="pending"
- Job status=success, password="abc" → 200，JSON password=="abc"
- Job status=failed, error="未找到密码" → 200，JSON error=="未找到密码"

测试内临时注册 api_bp（不在 create_app 中注册，便于单元测试按需挂载）。
"""

from app import db
from app.models import Job
from app.routes.api import api_bp


def _make_job(**kwargs):
    """创建并提交一条 Job 记录，返回 job_id。

    默认字段满足模型 NOT NULL 约束；可通过 kwargs 覆盖任意字段。
    """
    defaults = {
        "filename": "test.zip",
        "file_path": "/tmp/test.zip",
        "format": "zip",
        "strategy": "brute",
        "params": {"charset": "abc", "min_len": 1, "max_len": 3},
        "workers": 2,
        "status": "pending",
    }
    defaults.update(kwargs)
    job = Job(**defaults)
    db.session.add(job)
    db.session.commit()
    return job.id


def _client_with_api(app):
    """注册 api_bp 并返回 test client。

    每个测试用例独立注册蓝图，避免污染 app/__init__.py。
    """
    app.register_blueprint(api_bp)
    return app.test_client()


# ---------- Job 不存在 ----------


def test_job_not_found_returns_404(app):
    """Job 不存在时应返回 404，且 JSON 含 "error" 字段。"""
    client = _client_with_api(app)
    resp = client.get("/api/jobs/9999")
    assert resp.status_code == 404
    data = resp.get_json()
    assert data is not None
    assert "error" in data


# ---------- pending ----------


def test_job_pending_returns_basic_fields(app):
    """status=pending 的 Job 应返回 200，JSON 含 id/status/filename，status=="pending"。"""
    job_id = _make_job(status="pending", filename="hello.zip")
    client = _client_with_api(app)
    resp = client.get(f"/api/jobs/{job_id}")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["id"] == job_id
    assert data["status"] == "pending"
    assert data["filename"] == "hello.zip"


# ---------- success ----------


def test_job_success_returns_password(app):
    """status=success 时应返回 password 字段且值等于 db.Job.password。"""
    job_id = _make_job(status="success", password="abc")
    client = _client_with_api(app)
    resp = client.get(f"/api/jobs/{job_id}")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["password"] == "abc"


# ---------- failed ----------


def test_job_failed_returns_error(app):
    """status=failed 时应返回 error 字段且值等于 db.Job.error。"""
    job_id = _make_job(status="failed", error="未找到密码")
    client = _client_with_api(app)
    resp = client.get(f"/api/jobs/{job_id}")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "failed"
    assert data["error"] == "未找到密码"
