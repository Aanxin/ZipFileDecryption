"""WSGI 运行时入口。

设计说明：
- ``create_app()`` 保持轻量，不在内部注册蓝图（便于单元测试按需挂载单个蓝图，
  避免每个测试都加载全部路由依赖）。
- 生产 / 容器运行时（gunicorn）由本模块统一注册所有蓝图后暴露 ``app``。

用法：
    gunicorn -b 0.0.0.0:5000 'app.wsgi:app'
"""

from app import create_app
from app.routes.api import api_bp
from app.routes.jobs import jobs_bp
from app.routes.main import main_bp
from app.routes.settings import settings_bp

# 构造应用实例并注册全部蓝图，供 gunicorn 等 WSGI 服务器加载
app = create_app()
app.register_blueprint(main_bp)
app.register_blueprint(jobs_bp)
app.register_blueprint(api_bp)
app.register_blueprint(settings_bp)
