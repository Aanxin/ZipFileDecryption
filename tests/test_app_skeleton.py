"""T1 — 应用骨架测试。

验证 create_app() 工厂、/health 路由、配置覆盖、db 初始化、启动清理僵尸 running。
"""

from flask import Flask

from app import create_app, db
from app.models import Job


def test_create_app_returns_flask_instance(tmp_path):
    """create_app() 应返回 Flask 实例。"""
    application = create_app(
        config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 't.db').as_posix()}"}
    )
    assert isinstance(application, Flask)


def test_health_endpoint_returns_ok(client):
    """/health 应返回 200 且响应体包含 'ok'。"""
    response = client.get("/health")
    assert response.status_code == 200
    assert b"ok" in response.data


def test_config_overrides_take_effect(tmp_path):
    """config_overrides 应能覆盖配置项（如 SECRET_KEY）。"""
    custom_secret = "overridden-secret-key"
    application = create_app(
        config_overrides={
            "SECRET_KEY": custom_secret,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 't.db').as_posix()}",
        }
    )
    assert application.config["SECRET_KEY"] == custom_secret


def test_db_is_initialized(app):
    """db 实例应存在且已初始化（app.extensions 含 sqlalchemy）。"""
    assert "sqlalchemy" in app.extensions
    assert db is not None


def test_startup_marks_stale_running_jobs_as_interrupted(tmp_path):
    """R6：create_app 启动时把上次崩溃残留的 status='running' 的 Job 置为 interrupted。

    场景：进程重启后，旧 daemon 线程已死，但 db 里 Job.status 仍是 running。
    不清理会永远卡在 running；置为 interrupted 保留 tried 进度，用户可点「继续」恢复。
    """
    db_uri = f"sqlite:///{(tmp_path / 'stale.db').as_posix()}"

    # 第一次 create_app 建表，造一个 running 的 Job（已有 tried 进度）
    app1 = create_app(config_overrides={"SQLALCHEMY_DATABASE_URI": db_uri})
    with app1.app_context():
        job = Job(
            filename="stale.zip",
            file_path="/uploads/stale.zip",
            format="zip",
            strategy="brute",
            params={"charset": "abc", "min_len": 1, "max_len": 3},
            workers=2,
            status="running",
            tried=42,
            total=39,
        )
        db.session.add(job)
        db.session.commit()
        job_id = job.id

    # 第二次 create_app（模拟重启）：应把 running 置为 interrupted，保留 tried
    app2 = create_app(config_overrides={"SQLALCHEMY_DATABASE_URI": db_uri})
    with app2.app_context():
        loaded = db.session.get(Job, job_id)
        assert loaded.status == "interrupted"
        assert loaded.error == "进程重启中断，可点击「继续」恢复"
        # tried 进度保留，不重置；finished_at 不写（任务未终结）
        assert loaded.tried == 42
        assert loaded.total == 39
        assert loaded.finished_at is None
