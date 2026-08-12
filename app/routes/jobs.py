"""任务管理路由：列表 / 详情 / 启动 / 取消 / 重试。

- GET  /jobs                  列出所有 Job（按 created_at desc），渲染 jobs.html
- GET  /jobs/<int:job_id>     渲染 job_detail.html；Job 不存在 → 404
- POST /jobs/<int:job_id>/start   调 submit_crack_job(job_id) 启动，302 到详情页；
                                  running/success 不重复启动；不存在 → 404
- POST /jobs/<int:job_id>/cancel  在 db.Job.cancelled 写 True，302 到详情页；
                                  不存在 → 404
- POST /jobs/<int:job_id>/retry   复制关键字段创建新 pending Job，302 到新 Job 详情页；
                                  不存在 → 404
"""

from flask import Blueprint, abort, redirect, render_template, url_for

from app import db
from app.models import Job
from app.tasks import submit_crack_job

jobs_bp = Blueprint("jobs", __name__)


@jobs_bp.route("/jobs")
def job_list():
    """任务列表：按创建时间倒序展示所有 Job。"""
    jobs = Job.query.order_by(Job.created_at.desc()).all()
    return render_template("jobs.html", jobs=jobs)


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

