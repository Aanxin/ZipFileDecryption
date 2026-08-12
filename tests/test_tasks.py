"""破解任务测试。

验证：
- 成功：找到密码后 Job.status="success"、password 正确、tried>0、finished_at 非 None
- 找不到：所有候选尝试完毕后 status="failed"、error 含"未找到密码"
- 取消：_is_cancelled 返回 True 时 status="cancelled"
- 进度上报：成功场景中 Job.tried 最终 > 0
- 未知策略：strategy="unknown" 抛 ValueError，且 Job.status="failed"
- submit_crack_job：TESTING 同步、非 TESTING 起线程
"""

import pyzipper
import pytest

from app import db
from app.models import Job
from app.tasks import crack_job, submit_crack_job


def _make_encrypted_zip(path, password, content=b"hello"):
    """用 pyzipper 创建 AES 加密 zip fixture。"""
    with pyzipper.AESZipFile(
        str(path),
        "w",
        compression=pyzipper.ZIP_DEFLATED,
        encryption=pyzipper.WZ_AES,
    ) as zf:
        zf.setpassword(password.encode())
        zf.writestr("secret.txt", content)


def _create_job(tmp_path, zip_name, password, strategy="brute", params=None):
    """创建一个加密 zip 与对应 Job 记录，返回 (zip_path, job_id)。"""
    zip_path = tmp_path / zip_name
    _make_encrypted_zip(zip_path, password)
    if params is None:
        params = {"charset": "abc", "min_len": 3, "max_len": 3}
    job = Job(
        filename=zip_name,
        file_path=str(zip_path),
        format="zip",
        strategy=strategy,
        params=params,
        workers=2,
    )
    db.session.add(job)
    db.session.commit()
    return str(zip_path), job.id


# ---------- 成功 ----------


def test_crack_job_success(app, tmp_path, monkeypatch):
    """密码 "abc" + charset="abc" min=max=3 应成功找到密码。"""
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)

    _, job_id = _create_job(tmp_path, "ok.zip", password="abc")

    result = crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert job.status == "success"
    assert job.password == "abc"
    assert job.tried > 0
    assert job.finished_at is not None
    assert result == "success"


# ---------- 找不到密码 ----------


def test_crack_job_not_found(app, tmp_path, monkeypatch):
    """密码 "xyz" 不在 charset "abc" 内，应 status=failed 且 error 含"未找到密码"。"""
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)

    _, job_id = _create_job(tmp_path, "nofound.zip", password="xyz")

    result = crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert job.status == "failed"
    assert job.error is not None
    assert "未找到密码" in job.error
    assert job.password is None
    assert job.finished_at is not None
    assert result == "failed"


# ---------- 取消 ----------


def test_crack_job_cancelled(app, tmp_path, monkeypatch):
    """_is_cancelled 始终返回 True，应 status=cancelled。"""
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: True)

    _, job_id = _create_job(tmp_path, "cancel.zip", password="abc")

    result = crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert job.status == "cancelled"
    assert job.password is None
    assert job.finished_at is not None
    assert result == "cancelled"


# ---------- 进度上报 ----------


def test_crack_job_progress_reported(app, tmp_path, monkeypatch):
    """成功场景中 progress_cb 至少更新过 Job.tried，最终 tried > 0。"""
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)

    _, job_id = _create_job(tmp_path, "progress.zip", password="abc")

    result = crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert job.tried > 0
    assert job.status == "success"
    assert result == "success"


# ---------- 未知策略 ----------


def test_crack_job_unknown_strategy(app, tmp_path, monkeypatch):
    """strategy="unknown" 应让任务失败：status=failed 且抛 ValueError。"""
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)

    zip_path = tmp_path / "unk.zip"
    _make_encrypted_zip(zip_path, "abc")
    job = Job(
        filename="unk.zip",
        file_path=str(zip_path),
        format="zip",
        strategy="unknown",
        params={},
        workers=2,
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    # 普通函数调用，未知策略直接抛 ValueError
    with pytest.raises(ValueError):
        crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert job.status == "failed"
    assert job.error is not None
    assert job.finished_at is not None


# ---------- submit_crack_job ----------


def test_submit_crack_job_in_testing_runs_synchronously(app, tmp_path, monkeypatch):
    """TESTING=True 时 submit_crack_job 同步执行 crack_job，调用后 Job 已 success。"""
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)
    _, job_id = _create_job(tmp_path, "sync.zip", password="abc")

    submit_crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert job.status == "success"
    assert job.password == "abc"


def test_submit_crack_job_in_prod_starts_thread(app, tmp_path, monkeypatch):
    """非 TESTING 模式下 submit_crack_job 应启动 daemon 线程而非同步调用。"""
    # 关闭 TESTING，走生产分支
    app.config["TESTING"] = False

    started_threads = []

    class _FakeThread:
        def __init__(self, target=None, daemon=False):
            self.target = target
            self.daemon = daemon
            started_threads.append(self)

        def start(self):
            # 不真正启动，仅记录被调用
            pass

    monkeypatch.setattr("app.tasks.threading.Thread", _FakeThread)

    # 屏蔽 crack_job 以防被误同步调用
    crack_job_called = {"count": 0}
    orig_crack_job = monkeypatch.setattr(
        "app.tasks.crack_job", lambda *a, **kw: crack_job_called.__setitem__("count", crack_job_called["count"] + 1)
    )

    _, job_id = _create_job(tmp_path, "thread.zip", password="abc")

    submit_crack_job(job_id)

    # 应起一个线程
    assert len(started_threads) == 1
    assert started_threads[0].daemon is True
    # crack_job 不应被同步调用（_runner 内部才调，但 _runner 未启动）
    assert crack_job_called["count"] == 0


# ---------- 中断继续 ----------


def test_crack_job_resume_from_interrupted(app, tmp_path, monkeypatch):
    """interrupted 状态的 Job 调 crack_job 后应从 tried 处续跑并找到密码。

    场景：charset='abcd' min=1 max=1，4 个候选 a/b/c/d，密码设为 'd'（第 4 个）。
    预先置 status='interrupted'、tried=3，期望 crack_job 调 runner 跳过前 3 个，
    只试 'd' 命中，最终 status='success'。
    """
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)

    zip_path = tmp_path / "resume.zip"
    _make_encrypted_zip(zip_path, "d")
    job = Job(
        filename="resume.zip",
        file_path=str(zip_path),
        format="zip",
        strategy="brute",
        params={"charset": "abcd", "min_len": 1, "max_len": 1},  # total = 4
        workers=1,
        status="interrupted",
        tried=3,
        total=4,
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    result = crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert result == "success"
    assert job.status == "success"
    assert job.password == "d"
    # tried 从 3 起步累加，最终到 4（不重置为 0/1）
    assert job.tried == 4


def test_crack_job_resume_clears_cancelled_flag(app, tmp_path, monkeypatch):
    """继续执行时应清空 cancelled 标志，避免上一轮残留导致立即取消。

    场景：interrupted Job 同时有 cancelled=True（上一轮被取消后进程重启），
    crack_job 启动时应重置 cancelled=False，按正常流程跑完。
    """
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)

    zip_path = tmp_path / "clear_cancel.zip"
    _make_encrypted_zip(zip_path, "abc")
    job = Job(
        filename="clear_cancel.zip",
        file_path=str(zip_path),
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 3, "max_len": 3},
        workers=2,
        status="interrupted",
        tried=0,
        cancelled=True,  # 残留的取消标志
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    # 应成功找到密码（而非因残留 cancelled 被立即取消）
    assert job.status == "success"
    assert job.password == "abc"
    assert job.cancelled is False


def test_crack_job_resume_preserves_total(app, tmp_path, monkeypatch):
    """继续执行时不应覆盖已有 total（避免重复计算）。"""
    monkeypatch.setattr("app.tasks._is_cancelled", lambda job_id: False)

    zip_path = tmp_path / "total.zip"
    # 密码 "ccc" 位于 charset="abc" min=3 max=3 序列末尾（index 26），
    # skip=10 后仍在剩余候选内，可被命中
    _make_encrypted_zip(zip_path, "ccc")
    job = Job(
        filename="total.zip",
        file_path=str(zip_path),
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 3, "max_len": 3},  # total = 27
        workers=2,
        status="interrupted",
        tried=10,
        total=27,  # 已存在的 total
    )
    db.session.add(job)
    db.session.commit()
    job_id = job.id

    crack_job(job_id)

    db.session.expunge_all()
    job = db.session.get(Job, job_id)
    assert job.status == "success"
    assert job.password == "ccc"
    # total 应保持不变（不被重新赋值）
    assert job.total == 27


# ---------- _is_cancelled ----------


def test_is_cancelled_returns_true_when_job_deleted(app):
    """Job 不存在（已被清理）时 _is_cancelled 应返回 True。

    这支持 clear_all 功能：删除 Job 后 daemon 线程应停止 runner。
    """
    from app.tasks import _is_cancelled

    # 不存在的 job_id
    assert _is_cancelled(99999) is True


def test_is_cancelled_returns_false_when_not_cancelled(app):
    """Job 存在且 cancelled=False 时返回 False。"""
    from app.tasks import _is_cancelled

    job = Job(
        filename="t.zip",
        file_path="/uploads/t.zip",
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 1, "max_len": 3},
        workers=2,
        status="running",
    )
    db.session.add(job)
    db.session.commit()

    assert _is_cancelled(job.id) is False


def test_is_cancelled_returns_true_when_cancelled_flag_set(app):
    """Job 存在且 cancelled=True 时返回 True。"""
    from app.tasks import _is_cancelled

    job = Job(
        filename="t.zip",
        file_path="/uploads/t.zip",
        format="zip",
        strategy="brute",
        params={"charset": "abc", "min_len": 1, "max_len": 3},
        workers=2,
        status="running",
        cancelled=True,
    )
    db.session.add(job)
    db.session.commit()

    assert _is_cancelled(job.id) is True
