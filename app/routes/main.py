"""首页与上传路由（main_bp）。

GET /：渲染 index.html 上传表单（默认值从 Setting 表读取）
POST /：multipart 上传 → 保存 → 大小校验 → 格式检测 → 组装 params →
       创建 Job（pending）→ 重定向到 /jobs/<id>

错误处理：
- 未选文件（file.filename 为空）→ 400
- 文件大小超 Setting 表 max_file_size → 413（删除已存文件）
- detect_format 抛 ValueError（无法识别）→ 400（删除已存文件）
"""

import os
import uuid

from flask import Blueprint, current_app, redirect, render_template, request

from app import db
from app.models import Job, get_setting
from app.routes.settings import DEFAULTS, load_settings
from core.archive import detect_format

main_bp = Blueprint("main", __name__)


@main_bp.route("/", methods=["GET", "POST"])
def index():
    """首页：GET 渲染表单；POST 处理上传。"""
    if request.method != "POST":
        return render_template("index.html", **load_settings())
    return _handle_upload()


def _handle_upload():
    """处理 POST 上传：保存 → 校验 → 建 Job → 重定向。

    返回 Flask response 对象（重定向或错误响应）。
    """
    # 上传目录不存在则创建
    upload_folder = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_folder, exist_ok=True)

    file = request.files.get("file")
    # 未选文件（file 缺失或 filename 为空）→ 400
    if file is None or not file.filename:
        return "未选择文件", 400

    # 唯一文件名：uuid + 原扩展名，避免同名冲突
    _, ext = os.path.splitext(file.filename)
    unique_name = f"{uuid.uuid4().hex}{ext}"
    save_path = os.path.join(upload_folder, unique_name)
    file.save(save_path)

    # 文件大小校验：从 Setting 表读取 max_file_size（字节），缺省用 DEFAULTS。
    # 注意：不能读 current_app.config["MAX_FILE_SIZE"]，那是 Config 类的硬编码值，
    # 用户在设置页修改的值只写入 Setting 表，不更新 config，否则修改不生效。
    max_size = int(get_setting("max_file_size", DEFAULTS["max_file_size"]))
    if os.path.getsize(save_path) > max_size:
        os.remove(save_path)
        return "文件过大", 413

    # 格式检测：detect_format 抛 ValueError → 400 并删除已存文件
    try:
        fmt = detect_format(save_path)
    except ValueError:
        os.remove(save_path)
        return "无法识别压缩包格式", 400

    # 按 strategy 组装 params dict；表单未传的字段从 Setting 兜底
    strategy = request.form.get("strategy", "brute")
    if strategy == "brute":
        params = {
            "charset": request.form.get("charset") or get_setting(
                "default_charset", DEFAULTS["default_charset"]
            ),
            "min_len": int(
                request.form.get("min_len")
                or get_setting("default_min_len", DEFAULTS["default_min_len"])
            ),
            "max_len": int(
                request.form.get("max_len")
                or get_setting("default_max_len", DEFAULTS["default_max_len"])
            ),
        }
    elif strategy == "dictionary":
        params = {"dict_path": request.form.get("dict_path", "")}
    elif strategy == "mask":
        params = {"mask": request.form.get("mask", "")}
    else:
        # 未知策略 → 400 并删除已存文件
        os.remove(save_path)
        return "未知策略", 400

    # workers：表单传了就用表单值，否则取 Setting default_workers（缺省 "4"）转 int
    workers_raw = request.form.get("workers")
    if workers_raw:
        workers = int(workers_raw)
    else:
        workers = int(
            get_setting("default_workers", DEFAULTS["default_workers"])
        )

    # 创建 Job（status 默认 pending）并提交
    job = Job(
        filename=file.filename,
        file_path=save_path,
        format=fmt,
        strategy=strategy,
        params=params,
        workers=workers,
    )
    db.session.add(job)
    db.session.commit()

    # 重定向到任务详情页（302）
    return redirect(f"/jobs/{job.id}")
