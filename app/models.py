"""数据模型（SQLAlchemy）。

包含两张表：
- Job：一次压缩包破解任务的完整状态记录
- Setting：应用级 key-value 配置项

并暴露模块级辅助函数 get_setting / set_setting，供路由层直接使用。
"""

from datetime import datetime

from app import db


class Job(db.Model):
    """破解任务记录。"""

    __tablename__ = "jobs"

    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)         # 上传文件名
    file_path = db.Column(db.String(512), nullable=False)        # 服务器存储路径
    format = db.Column(db.String(10), nullable=False)             # zip/rar/7z
    strategy = db.Column(db.String(20), nullable=False)           # brute/dictionary/mask
    params = db.Column(db.JSON, nullable=False)                   # 策略参数 dict
    workers = db.Column(db.Integer, nullable=False, default=4)
    status = db.Column(db.String(20), nullable=False, default="pending")
    # status 取值：pending / running / success / failed / cancelled / interrupted
    # interrupted：进程重启打断的 running 任务，可由用户点击「继续」恢复（runner 从 tried 处续跑）
    password = db.Column(db.String(255), nullable=True)           # 找到的密码
    tried = db.Column(db.Integer, nullable=False, default=0)
    total = db.Column(db.BigInteger, nullable=True)               # None 表示未知；BigInteger 避免大空间溢出
    error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    finished_at = db.Column(db.DateTime, nullable=True)
    # 取消标志：cancel 路由写入 True，crack_job 轮询本列判断是否取消
    cancelled = db.Column(db.Boolean, nullable=False, default=False)


class Setting(db.Model):
    """应用级 key-value 配置项。"""

    __tablename__ = "settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(512), nullable=False)


def get_setting(key, default=None):
    """读取配置项；不存在时返回 default。需在 app_context 内调用。"""
    s = db.session.get(Setting, key)
    if s is None:
        return default
    return s.value


def set_setting(key, value):
    """写入配置项；已存在则覆盖（upsert）。需在 app_context 内调用。"""
    s = db.session.get(Setting, key)
    if s is None:
        s = Setting(key=key, value=value)
        db.session.add(s)
    else:
        s.value = value
    db.session.commit()
    return s
