"""任务管理路由：列表 / 详情 / 启动 / 取消 / 重试 / 清理已完成 / 清理所有。

- GET  /jobs                  列出所有 Job（按 created_at desc），渲染 jobs.html
- GET  /jobs/<int:job_id>     渲染 job_detail.html；Job 不存在 → 404
- POST /jobs/<int:job_id>/start   调 submit_crack_job(job_id) 启动，302 到详情页；
                                  running/success 不重复启动；不存在 → 404
- POST /jobs/<int:job_id>/cancel  在 db.Job.cancelled 写 True，302 到详情页；
                                  不存在 → 404
- POST /jobs/<int:job_id>/retry   复制关键字段创建新 pending Job，302 到新 Job 详情页；
                                  不存在 → 404
- POST /jobs/clear               清理所有终态任务（success/failed/cancelled/interrupted）
                                  及其上传文件，保留 pending/running；302 回列表页
- POST /jobs/clear-all            清理所有任务及上传文件（含 running/pending），
                                  对 running 任务先置 cancelled=True 通知 daemon 线程停止
"""

import os

from flask import Blueprint, abort, current_app, redirect, render_template, url_for

from app import db
from app.models import Job
from app.tasks import submit_crack_job

# 终态状态：这些任务可被「清理已完成」按钮删除
_TERMINAL_STATUSES = ("success", "failed", "cancelled", "interrupted")

jobs_bp = Blueprint("jobs", __name__)


@jobs_bp.route("/jobs")
def job_list():
    """任务列表：按创建时间倒序展示所有 Job。

    同时计算 has_finished（是否存在终态任务），用于决定是否显示「清理已完成」按钮。
    """
    jobs = Job.query.order_by(Job.created_at.desc()).all()
    has_finished = any(j.status in _TERMINAL_STATUSES for j in jobs)
    return render_template("jobs.html", jobs=jobs, has_finished=has_finished)


@jobs_bp.route("/jobs/<int:job_id>")
def job_detail(job_id):
    """任务详情：Job 不存在 → 404。"""
    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)
    return render_template("job_detail.html", job=job)


@jobs_bp.route("/jobs/<int:job_id>/start", methods=["POST"])
def start_job(job_id):
    """启动破解任务：调 submit_crack_job(job_id)，重定向到详情页。

    running/success 状态不重复启动；interrupted 状态会触发继续（runner 从 tried 处续跑）。
    Job 不存在 → 404。
    """
    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)
    if job.status not in ("running", "success"):
        submit_crack_job(job_id)
    return redirect(url_for("jobs.job_detail", job_id=job_id))


@jobs_bp.route("/jobs/<int:job_id>/cancel", methods=["POST"])
def cancel_job(job_id):
    """取消任务：写 db.Job.cancelled=True，重定向到详情页。

    实际置 status=cancelled 由后台 daemon 线程在下一批 cancel_check 时完成。
    Job 不存在 → 404。
    """
    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)
    job.cancelled = True
    db.session.commit()
    return redirect(url_for("jobs.job_detail", job_id=job_id))


@jobs_bp.route("/jobs/<int:job_id>/retry", methods=["POST"])
def retry_job(job_id):
    """重试：复制关键字段创建新 pending Job，重定向到新 Job 详情页。

    复制字段：filename / file_path / format / strategy / params / workers。
    Job 不存在 → 404。
    """
    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)
    new_job = Job(
        filename=job.filename,
        file_path=job.file_path,
        format=job.format,
        strategy=job.strategy,
        params=job.params,
        workers=job.workers,
        status="pending",
    )
    db.session.add(new_job)
    db.session.commit()
    return redirect(url_for("jobs.job_detail", job_id=new_job.id))


@jobs_bp.route("/jobs/clear", methods=["POST"])
def clear_finished():
    """清理所有终态任务（success/failed/cancelled/interrupted）。

    同时删除这些任务对应的上传文件，避免残留孤儿文件占用磁盘。
    保留 pending/running 任务。完成后 302 重定向回列表页。
    """
    finished_jobs = Job.query.filter(Job.status.in_(_TERMINAL_STATUSES)).all()
    for job in finished_jobs:
        # 删除上传的压缩包文件（若存在）；忽略不存在的情况
        if job.file_path and os.path.exists(job.file_path):
            try:
                os.remove(job.file_path)
            except OSError:
                # 文件删除失败不应阻塞任务记录清理
                pass
        db.session.delete(job)
    db.session.commit()
    return redirect(url_for("jobs.job_list"))


@jobs_bp.route("/jobs/clear-all", methods=["POST"])
def clear_all():
    """清理所有任务及上传文件（含 running/pending）。

    步骤：
    1. 对所有 running 任务置 cancelled=True（通知 daemon 线程在下一批 cancel_check 时停止）
    2. 删除 uploads/ 目录下所有文件（保留目录本身）
    3. 删除所有 Job 记录

    注意：daemon 线程在 Job 被删除后，_is_cancelled 会因 Job 不存在而返回 True，
    从而停止 runner。若线程在 Job 删除前已检测到 cancelled=True，则正常走取消分支。
    """
    # 1. 通知所有 running 任务的 daemon 线程停止
    for job in Job.query.filter_by(status="running").all():
        job.cancelled = True
    db.session.commit()

    # 2. 删除上传目录下所有文件（保留目录本身）
    upload_folder = current_app.config["UPLOAD_FOLDER"]
    if os.path.isdir(upload_folder):
        for name in os.listdir(upload_folder):
            fp = os.path.join(upload_folder, name)
            if os.path.isfile(fp):
                try:
                    os.remove(fp)
                except OSError:
                    pass

    # 3. 删除所有 Job 记录
    Job.query.delete()
    db.session.commit()
    return redirect(url_for("jobs.job_list"))

