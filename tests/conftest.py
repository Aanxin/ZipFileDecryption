"""pytest 公共 fixture：提供 Flask test client 与临时 SQLite 数据库，确保测试隔离。"""

import os
import sys

# 将项目根目录加入 sys.path，便于跨调用方式导入 app / core 包
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app import create_app, db


@pytest.fixture()
def app(tmp_path):
    """构造使用临时 SQLite 文件的 Flask app，保证每个测试用例数据库互相隔离。"""
    db_file = tmp_path / "test_cracker.db"
    config_overrides = {
        # 使用临时路径下的 sqlite 文件，避免污染项目目录
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
        "TESTING": True,
    }
    application = create_app(config_overrides=config_overrides)

    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Flask test client。"""
    return app.test_client()
