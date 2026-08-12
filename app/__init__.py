"""Flask 应用工厂。"""

import logging
from datetime import datetime

from flask import Flask
from flask_sqlalchemy import SQLAlchemy

# 全局 db 实例，供 models.py 及路由层引用
db = SQLAlchemy()


def create_app(config_overrides=None):
    """创建并配置 Flask 应用。

    Args:
        config_overrides: 可选的 dict，用于覆盖默认配置项。

    Returns:
        配置完成的 Flask 应用实例。
    """
    app = Flask(__name__)
    app.config.from_object("app.config.Config")
    if config_overrides:
        app.config.update(config_overrides)

    db.init_app(app)

    with app.app_context():
        from app import models  # noqa: F401 触发模型注册到 db.Model

        db.create_all()

        # 启动清理：把上次崩溃残留的 status='running' 的 Job 置为 interrupted。
        # daemon 线程已随进程退出而消亡，但 db 里 status 仍是 running 会永远卡住。
        # interrupted 状态保留 tried 进度，用户可在前端点击「继续」恢复（runner 从 tried 处续跑）。
        # 旧 schema 残留（缺列）会让查询失败，此时跳过——用户应删 data/cracker.db 重建。
        try:
            from app.models import Job

            stale = Job.query.filter_by(status="running").all()
            for j in stale:
                j.status = "interrupted"
                j.error = "进程重启中断，可点击「继续」恢复"
                # 不写 finished_at：任务尚未终结，仅被打断
            if stale:
                db.session.commit()
        except Exception as e:
            logging.getLogger("app").warning(
                "启动清理失败（可能 db schema 旧）: %s；如需重置请删除 data/cracker.db", e
            )

    @app.route("/health")
    def health():
        return "ok", 200

    return app
