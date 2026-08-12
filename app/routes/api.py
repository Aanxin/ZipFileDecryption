"""进度轮询 JSON API。

- GET /api/jobs/<int:job_id>：返回 Job 状态 JSON
  前端每秒轮询本接口获取进度。
"""

from flask import Blueprint, jsonify

from app import db
from app.models import Job

api_bp = Blueprint("api", __name__)


@api_bp.get("/api/jobs/<int:job_id>")
def get_job(job_id: int):
    """返回单个 Job 的状态 JSON。

    Job 不存在 → 404 + {"error": "job not found"}
    """
    job = db.session.get(Job, job_id)
    if job is None:
        return jsonify({"error": "job not found"}), 404

    return jsonify(
        {
            "id": job.id,
            "status": job.status,
            "tried": job.tried,
            "total": job.total,
            "password": job.password,
            "error": job.error,
            "strategy": job.strategy,
            "filename": job.filename,
        }
    )
