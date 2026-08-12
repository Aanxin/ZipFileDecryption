"""应用配置。"""

import os


class Config:
    """默认配置类。

    所有配置项均可被 create_app(config_overrides=...) 覆盖。
    """

    # 密钥：优先读取环境变量，默认值仅用于开发
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret")

    # 容器内 data 卷挂载到 /app/data。必须用绝对路径（4 个斜杠 = sqlite 绝对路径语法），
    # 否则 Flask-SQLAlchemy 3.x 会把相对路径相对到 instance_path 而报 "unable to open database file"。
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "SQLALCHEMY_DATABASE_URI", "sqlite:////app/data/cracker.db"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # 上传文件存储目录
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", "uploads")

    # 上传文件大小上限从 Setting 表的 max_file_size 读取（字节），
    # 不再在此硬编码，否则用户在设置页修改后不生效。
