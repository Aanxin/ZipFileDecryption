"""破解任务。

crack_job 在 Flask 请求内由 submit_crack_job 起 daemon 线程执行（TESTING
模式下同步调用）。取消信号与进度均通过 SQLite（db.Job）传递，无外部依赖。

执行流程：
1. 读取 Job 记录，置 status=running
2. 根据 Job.strategy + params 构造密码生成器
3. 调用 core.runner.run（多线程尝试所有候选密码）
4. 通过 progress_cb 回写 Job.tried
5. 通过 cancel_check 查询 db.Job.cancelled
6. 根据 runner 返回值与取消标志写回最终 status / password / error / finished_at
"""

import threading
from datetime import datetime
from typing import Optional

from flask import current_app

from app import db
from app.models import Job, get_setting
from app.routes.settings import DEFAULTS
from core.runner import run as runner_run
from core.strategies.brute import BruteForceGenerator
from core.strategies.dictionary import DictionaryGenerator
from core.strategies.mask import MaskGenerator


def _make_generator(job: Job):
    """根据 Job.strategy + params 构造密码生成器。

    Raises:
        ValueError: 未知策略。
    """
    p = job.params or {}
    if job.strategy == "brute":
        return BruteForceGenerator(p["charset"], p["min_len"], p["max_len"])
    if job.strategy == "dictionary":
        return DictionaryGenerator(p["dict_path"])
    if job.strategy == "mask":
        return MaskGenerator(p["mask"])
    raise ValueError(f"未知策略: {job.strategy}")


def _is_cancelled(job_id) -> bool:
    """检查 db.Job.cancelled 标志。测试可 monkeypatch 替换。

    Job 不存在（已被清理）也视为已取消，让 runner 停止，避免 daemon 线程
    在 Job 被删除后继续空转。
    """
    job = db.session.get(Job, int(job_id))
    return job is None or bool(job.cancelled)


def crack_job(job_id) -> str:
    """执行破解任务。读 Job → 构造生成器 → runner.run → 写回结果。

    支持中断继续：若调用前 Job.status=='interrupted'，则把 job.tried 作为 skip
    传给 runner_run，从已尝试处续跑；同时清空 cancelled 标志与 error，避免上一轮
    残留状态干扰本次执行。

    Args:
        job_id: Job 主键（int 或 str，内部 int 化）。

    Returns:
        最终 status 字符串（success / failed / cancelled）。

    Raises:
        ValueError: Job 不存在或策略未知（后者会先写回 status=failed 再抛出）。
    """
    job = db.session.get(Job, int(job_id))
    if job is None:
        raise ValueError(f"Job 不存在: {job_id}")

    # 中断继续：记录原 status，决定是否传 skip
    skip = job.tried if job.status == "interrupted" else 0
    # 重置取消标志与错误信息，保证本次执行干净
    job.cancelled = False
    job.error = None
    job.status = "running"
    db.session.commit()

    # 构造生成器；未知策略写回 failed 后重新抛出异常，便于上层捕获
    try:
        generator = _make_generator(job)
    except Exception as e:
        job.status = "failed"
        job.error = f"运行异常: {e}"
        job.finished_at = datetime.utcnow()
        db.session.commit()
        raise

    # 首次执行时才写 total；继续执行时 total 已存在，无需覆盖（保证不变）
    if job.total is None:
        job.total = generator.total()
        db.session.commit()

    def progress_cb(tried: int, total: Optional[int]) -> None:
        job.tried = tried
        db.session.commit()

    def cancel_check() -> bool:
        return _is_cancelled(job_id)

    # 读取限速配置：每秒最大尝试数，0 表示不限速
    rate_limit = int(get_setting("rate_limit", DEFAULTS["rate_limit"]))

    try:
        found = runner_run(
            file_path=job.file_path,
            fmt=job.format,
            generator=generator,
            workers=job.workers,
            progress_cb=progress_cb,
            cancel_check=cancel_check,
            skip=skip,
            rate_limit=rate_limit,
        )
    except Exception as e:
        job.status = "failed"
        job.error = f"运行异常: {e}"
        job.finished_at = datetime.utcnow()
        db.session.commit()
        raise

    job.finished_at = datetime.utcnow()
    if found is not None:
        job.status = "success"
        job.password = found
    else:
        # 区分取消与未找到：若已被请求取消，记 cancelled
        if _is_cancelled(job_id):
            job.status = "cancelled"
            job.error = "用户取消"
        else:
            job.status = "failed"
            job.error = "未找到密码"
    db.session.commit()

    return job.status


def submit_crack_job(job_id) -> None:
    """提交破解任务：生产环境起 daemon 线程，TESTING 模式同步执行。

    必须在请求 context 内捕获 app 实例传给线程——线程启动时请求可能已返回，
    current_app 会失效（RuntimeError: Working outside of application context）。
    """
    app = current_app._get_current_object()

    if app.config.get("TESTING"):
        crack_job(job_id)
        return

    def _runner():
        with app.app_context():
            try:
                crack_job(job_id)
            except Exception:
                # crack_job 内部已写回 status=failed，吞掉避免线程崩溃打印到 stderr
                pass

    threading.Thread(target=_runner, daemon=True).start()

