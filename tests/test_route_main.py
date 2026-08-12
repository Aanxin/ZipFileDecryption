"""T12 — 首页与上传路由测试。

验证 main_bp 蓝图：
- GET / 渲染上传表单（含 strategy 字段名）
- POST / multipart 上传 → 保存文件 → 检测格式 → 创建 Job → 302 重定向到 /jobs/<id>
- 上传空 file（filename=""）→ 400
- 上传未知格式（magic 不匹配）→ 400
- 文件大小超 MAX_FILE_SIZE → 413 且删除已存文件

fixture 策略：
- conftest 的 app fixture 为函数级，每个用例得到全新 app 实例；
  因此在测试函数内 `app.register_blueprint(main_bp)` 临时注册蓝图。
- 通过直接覆写 `app.config["UPLOAD_FOLDER"]` 指向 tmp_path 下的临时目录，
  避免上传文件污染项目目录。
"""

import io
import os

from app import db
from app.models import Job
from app.routes.main import main_bp


def _register(app, tmp_path):
    """注册 main_bp 并把 UPLOAD_FOLDER 指向 tmp_path/uploads。"""
    app.register_blueprint(main_bp)
    upload_dir = tmp_path / "uploads"
    app.config["UPLOAD_FOLDER"] = str(upload_dir)
    return upload_dir


def test_get_index_returns_form(app, client):
    """GET / 应返回 200 且响应体包含 'strategy' 字段名（表单存在）。"""
    app.register_blueprint(main_bp)

    response = client.get("/")
    assert response.status_code == 200
    # 表单中应出现 strategy 字段名
    assert b"strategy" in response.data


def test_get_index_form_defaults_from_settings(app, client):
    """GET / 表单的 charset/min_len/max_len/workers 默认值应来自 Setting 表。

    未设置时用 DEFAULTS 兜底；设置后用设置的值。
    """
    from app.models import set_setting

    app.register_blueprint(main_bp)
    with app.app_context():
        set_setting("default_charset", "xyz")
        set_setting("default_min_len", "2")
        set_setting("default_max_len", "8")
        set_setting("default_workers", "16")

    response = client.get("/")
    assert response.status_code == 200
    body = response.data.decode("utf-8")
    # charset input 的 value 应为 "xyz"
    assert 'name="charset" value="xyz"' in body
    # min_len/max_len/workers input 的 value 应为设置的值
    assert 'name="min_len" value="2"' in body
    assert 'name="max_len" value="8"' in body
    assert 'name="workers" value="16"' in body


def test_get_index_form_defaults_fallback_when_no_settings(app, client):
    """Setting 表为空时，GET / 表单应用 DEFAULTS 兜底。"""
    app.register_blueprint(main_bp)

    response = client.get("/")
    assert response.status_code == 200
    body = response.data.decode("utf-8")
    # DEFAULTS["default_charset"] = "abcdefghijklmnopqrstuvwxyz0123456789!@#$%^&*()-_=+"
    # Jinja2 autoescape 把 & 渲染为 &amp;（浏览器解析还原为 &，提交亦为 &，行为正确）
    assert (
        'name="charset" value="abcdefghijklmnopqrstuvwxyz0123456789!@#$%^&amp;*()-_=+"'
        in body
    )
    assert 'name="min_len" value="1"' in body
    assert 'name="max_len" value="6"' in body
    assert 'name="workers" value="4"' in body


def test_post_upload_creates_job_brute(app, client, tmp_path):
    """POST / 上传最小 zip 头 + brute 策略 → 302 重定向到 /jobs/<id>，Job 创建。"""
    _register(app, tmp_path)

    # 构造最小 zip 头（PK\x03\x04 + 20 字节填充）作为上传内容
    zip_data = b"PK\x03\x04" + b"\x00" * 20
    data = {
        "file": (io.BytesIO(zip_data), "test.zip"),
        "strategy": "brute",
        "charset": "abc",
        "min_len": "1",
        "max_len": "3",
        "workers": "2",
    }
    response = client.post("/", data=data, content_type="multipart/form-data")

    # 应重定向到 /jobs/<id>
    assert response.status_code == 302
    location = response.headers["Location"]
    assert location.startswith("/jobs/")

    # 数据库应存在对应 Job 记录
    with app.app_context():
        job = Job.query.first()
        assert job is not None
        assert job.format == "zip"
        assert job.strategy == "brute"
        assert "charset" in job.params
        assert job.params["charset"] == "abc"
        assert job.params["min_len"] == 1
        assert job.params["max_len"] == 3
        assert job.workers == 2
        assert job.status == "pending"
        assert job.filename == "test.zip"
        # file_path 指向服务器存储路径，文件应真实存在
        assert os.path.exists(job.file_path)


def test_post_upload_empty_file_returns_400(app, client, tmp_path):
    """上传空 file（filename=""）应返回 400。"""
    _register(app, tmp_path)

    data = {
        "file": (io.BytesIO(b""), ""),
        "strategy": "brute",
        "charset": "abc",
        "min_len": "1",
        "max_len": "3",
    }
    response = client.post("/", data=data, content_type="multipart/form-data")
    assert response.status_code == 400


def test_post_upload_unknown_format_returns_400(app, client, tmp_path):
    """上传未知格式（XXXX + 填充）应返回 400。"""
    _register(app, tmp_path)

    bad_data = b"XXXX" + b"\x00" * 20
    data = {
        "file": (io.BytesIO(bad_data), "bad.bin"),
        "strategy": "brute",
        "charset": "abc",
        "min_len": "1",
        "max_len": "3",
    }
    response = client.post("/", data=data, content_type="multipart/form-data")
    assert response.status_code == 400


def test_post_upload_oversize_returns_413_and_cleans_file(app, client, tmp_path):
    """上传文件超过 max_file_size 应返回 413 且删除已存文件。

    max_file_size 从 Setting 表读取（字节），不再读 app.config["MAX_FILE_SIZE"]。
    """
    from app.models import set_setting

    upload_dir = _register(app, tmp_path)
    # 临时把上限设到很小（8 字节），便于构造超限文件
    with app.app_context():
        set_setting("max_file_size", "8")

    # 24 字节内容，超过 8 字节上限
    big_data = b"PK\x03\x04" + b"\x00" * 20
    data = {
        "file": (io.BytesIO(big_data), "big.zip"),
        "strategy": "brute",
        "charset": "abc",
        "min_len": "1",
        "max_len": "3",
    }
    response = client.post("/", data=data, content_type="multipart/form-data")
    assert response.status_code == 413

    # 上传目录中不应残留任何文件
    if os.path.isdir(str(upload_dir)):
        remaining = os.listdir(str(upload_dir))
        assert remaining == [], f"超限文件应被删除，但残留: {remaining}"

    # 不应创建 Job 记录
    with app.app_context():
        assert Job.query.count() == 0


def test_post_upload_max_file_size_change_takes_effect(app, client, tmp_path):
    """验证设置页修改 max_file_size 后上传校验立即生效。

    场景：默认 100MB 时小文件可上传；改为 1 字节后同样的小文件被拒。
    这回归了「设置页修改大小不生效」的 bug：原代码读 config["MAX_FILE_SIZE"]
    硬编码值，不读 Setting 表。
    """
    from app.models import set_setting

    _register(app, tmp_path)
    zip_data = b"PK\x03\x04" + b"\x00" * 20  # 24 字节

    # 默认上限 100MB，24 字节文件应能上传
    data = {
        "file": (io.BytesIO(zip_data), "t.zip"),
        "strategy": "brute",
        "charset": "abc",
        "min_len": "1",
        "max_len": "3",
    }
    response = client.post("/", data=data, content_type="multipart/form-data")
    assert response.status_code == 302  # 上传成功

    # 清理上一轮创建的 Job 和文件，便于下一轮断言
    with app.app_context():
        for j in Job.query.all():
            if os.path.exists(j.file_path):
                os.remove(j.file_path)
            db.session.delete(j)
        db.session.commit()

    # 把上限改为 1 字节，同样的 24 字节文件应被拒（413）
    # 注意：BytesIO 在第一次 POST 后已关闭，需重新构造
    with app.app_context():
        set_setting("max_file_size", "1")
    data2 = {
        "file": (io.BytesIO(zip_data), "t.zip"),
        "strategy": "brute",
        "charset": "abc",
        "min_len": "1",
        "max_len": "3",
    }
    response = client.post("/", data=data2, content_type="multipart/form-data")
    assert response.status_code == 413  # 被拒


def test_post_upload_default_workers_from_setting(app, client, tmp_path):
    """未传 workers 时应使用 get_setting('default_workers', '4') 转 int。"""
    from app.models import set_setting

    _register(app, tmp_path)
    # 设置默认 workers=8
    with app.app_context():
        set_setting("default_workers", "8")

    zip_data = b"PK\x03\x04" + b"\x00" * 20
    data = {
        "file": (io.BytesIO(zip_data), "t.zip"),
        "strategy": "brute",
        "charset": "abc",
        "min_len": "1",
        "max_len": "3",
        # 故意不传 workers
    }
    response = client.post("/", data=data, content_type="multipart/form-data")
    assert response.status_code == 302

    with app.app_context():
        job = Job.query.first()
        assert job is not None
        assert job.workers == 8


def test_post_upload_brute_defaults_from_setting(app, client, tmp_path):
    """brute 策略：未传 charset/min_len/max_len 时应从 Setting 兜底。"""
    from app.models import set_setting

    _register(app, tmp_path)
    with app.app_context():
        set_setting("default_charset", "xyz")
        set_setting("default_min_len", "2")
        set_setting("default_max_len", "5")

    zip_data = b"PK\x03\x04" + b"\x00" * 20
    data = {
        "file": (io.BytesIO(zip_data), "t.zip"),
        "strategy": "brute",
        "workers": "2",
        # 故意不传 charset/min_len/max_len
    }
    response = client.post("/", data=data, content_type="multipart/form-data")
    assert response.status_code == 302

    with app.app_context():
        job = Job.query.first()
        assert job is not None
        assert job.params["charset"] == "xyz"
        assert job.params["min_len"] == 2
        assert job.params["max_len"] == 5
