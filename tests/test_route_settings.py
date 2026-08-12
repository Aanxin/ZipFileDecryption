"""T15 — 设置页路由测试。

验证 GET /settings 渲染表单（含缺省值）、POST /settings 校验与持久化。
测试内临时注册 settings_bp，不修改 app/__init__.py。
"""

import pytest

from app.models import get_setting, set_setting
from app.routes.settings import settings_bp


@pytest.fixture()
def client(app):
    """覆盖 conftest 的 client fixture，临时注册 settings_bp。"""
    app.register_blueprint(settings_bp)
    return app.test_client()


def test_get_settings_returns_200(client):
    """GET /settings 应返回 200，且响应体含字段名 default_workers。"""
    response = client.get("/settings")
    assert response.status_code == 200
    assert b"default_workers" in response.data


def test_get_settings_shows_defaults_when_empty(client):
    """Setting 表为空时，GET /settings 应显示默认值（default_workers 显示 "4"）。"""
    response = client.get("/settings")
    assert response.status_code == 200
    # 默认值 4 应作为 default_workers 输入框的值显示
    assert b'value="4"' in response.data


def test_post_settings_valid_redirects_and_persists(client, app):
    """POST /settings 合法值应返回 302，且 Setting 表对应 key 的 value 更新。

    max_file_size 以 MB 输入，存储时转为字节（100MB → 104857600 字节）。
    """
    response = client.post("/settings", data={
        "default_workers": "8",
        "default_charset": "abc012",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",  # 100 MB
        "rate_limit": "100",
    })
    assert response.status_code == 302
    # 校验数据库已更新（max_file_size 存储为字节）
    with app.app_context():
        assert get_setting("default_workers") == "8"
        assert get_setting("default_charset") == "abc012"
        assert get_setting("default_min_len") == "1"
        assert get_setting("default_max_len") == "6"
        assert get_setting("max_file_size") == "104857600"  # 100 * 1024 * 1024
        assert get_setting("rate_limit") == "100"


def test_get_settings_displays_max_file_size_in_mb(client, app):
    """GET /settings 应将 max_file_size 从字节转为 MB 显示。"""
    with app.app_context():
        set_setting("max_file_size", "104857600")  # 100MB in bytes
    response = client.get("/settings")
    assert response.status_code == 200
    body = response.data.decode("utf-8")
    # 表单应显示 100（MB），而非 104857600（字节）
    assert 'name="max_file_size" value="100"' in body
    assert "104857600" not in body


def test_post_settings_workers_zero_returns_400(client):
    """default_workers=0 应返回 400（小于 1）。"""
    response = client.post("/settings", data={
        "default_workers": "0",
        "default_charset": "abc",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",
        "rate_limit": "0",
    })
    assert response.status_code == 400


def test_post_settings_workers_over_64_returns_400(client):
    """default_workers=100 应返回 400（超过 64）。"""
    response = client.post("/settings", data={
        "default_workers": "100",
        "default_charset": "abc",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",
        "rate_limit": "0",
    })
    assert response.status_code == 400


def test_post_settings_workers_non_integer_returns_400(client):
    """default_workers=abc 应返回 400（非整数）。"""
    response = client.post("/settings", data={
        "default_workers": "abc",
        "default_charset": "abc",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",
        "rate_limit": "0",
    })
    assert response.status_code == 400


def test_post_settings_min_gt_max_returns_400(client):
    """default_min_len=5, default_max_len=3 应返回 400（min>max）。"""
    response = client.post("/settings", data={
        "default_workers": "4",
        "default_charset": "abc",
        "default_min_len": "5",
        "default_max_len": "3",
        "max_file_size": "100",
        "rate_limit": "0",
    })
    assert response.status_code == 400


def test_post_settings_empty_charset_returns_400(client):
    """default_charset 为空应返回 400。"""
    response = client.post("/settings", data={
        "default_workers": "4",
        "default_charset": "",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",
        "rate_limit": "0",
    })
    assert response.status_code == 400


# ---------- rate_limit 校验 ----------


def test_post_settings_rate_limit_negative_returns_400(client):
    """rate_limit=-1 应返回 400（必须 >= 0）。"""
    response = client.post("/settings", data={
        "default_workers": "4",
        "default_charset": "abc",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",
        "rate_limit": "-1",
    })
    assert response.status_code == 400


def test_post_settings_rate_limit_non_integer_returns_400(client):
    """rate_limit=abc 应返回 400（非整数）。"""
    response = client.post("/settings", data={
        "default_workers": "4",
        "default_charset": "abc",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",
        "rate_limit": "abc",
    })
    assert response.status_code == 400


def test_post_settings_rate_limit_zero_allowed(client, app):
    """rate_limit=0 应通过校验（表示不限速）并持久化。"""
    response = client.post("/settings", data={
        "default_workers": "4",
        "default_charset": "abc",
        "default_min_len": "1",
        "default_max_len": "6",
        "max_file_size": "100",
        "rate_limit": "0",
    })
    assert response.status_code == 302
    with app.app_context():
        assert get_setting("rate_limit") == "0"


def test_get_settings_renders_rate_limit_field(client):
    """GET /settings 应渲染 rate_limit 输入框。"""
    response = client.get("/settings")
    assert response.status_code == 200
    assert b"rate_limit" in response.data
