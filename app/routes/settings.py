"""设置页路由（蓝图）。

提供 GET /settings 渲染配置表单（带当前默认值），
POST /settings 校验并持久化到 Setting 表后重定向。
"""

from flask import Blueprint, render_template, request, redirect, url_for

from app.models import get_setting, set_setting

settings_bp = Blueprint("settings", __name__)

# 各配置项的缺省值（Setting 表无对应 key 时使用）
DEFAULTS = {
    "default_workers": "4",
    "default_charset": "abcdefghijklmnopqrstuvwxyz0123456789!@#$%^&*()-_=+",
    "default_min_len": "1",
    "default_max_len": "6",
    "max_file_size": "104857600",  # 100MB
    # CPU 限速：每秒最大尝试密码数，0 表示不限速（全速运行）
    "rate_limit": "0",
}


def load_settings():
    """从 Setting 表读取当前配置，缺省时用 DEFAULTS 填充。

    公共函数，供 main 蓝图复用（提交任务表单的默认值）。
    """
    return {key: get_setting(key, default) for key, default in DEFAULTS.items()}


# 1MB = 1024*1024 字节；max_file_size 在 Setting 表中以字节存储，
# 设置页以 MB 为单位显示与输入，_mb_to_bytes / _bytes_to_mb 负责边界换算。
_MB = 1024 * 1024


def _mb_to_bytes(mb_str: str) -> int:
    """MB 字符串转字节数。"""
    return int(mb_str) * _MB


def _bytes_to_mb(bytes_str: str) -> str:
    """字节数字符串转 MB 字符串（整除，向下取整）。"""
    return str(int(bytes_str) // _MB)


def _validate(form):
    """校验表单字段，返回 (ok: bool, error: str|None)。

    校验规则：
    - default_workers：整数且 1 <= n <= 64
    - default_min_len / default_max_len：整数 >= 1，且 min <= max
    - default_charset：非空字符串
    - max_file_size：整数 > 0
    """
    # default_workers：整数且 1 <= n <= 64
    workers_raw = form.get("default_workers", "")
    try:
        workers = int(workers_raw)
    except (TypeError, ValueError):
        return False, "default_workers 必须是整数"
    if not (1 <= workers <= 64):
        return False, "default_workers 必须在 1~64 之间"

    # default_charset：非空字符串
    charset = form.get("default_charset", "")
    if not charset:
        return False, "default_charset 不能为空"

    # default_min_len / default_max_len：整数 >= 1，且 min <= max
    try:
        min_len = int(form.get("default_min_len", ""))
    except (TypeError, ValueError):
        return False, "default_min_len 必须是整数"
    try:
        max_len = int(form.get("default_max_len", ""))
    except (TypeError, ValueError):
        return False, "default_max_len 必须是整数"
    if min_len < 1:
        return False, "default_min_len 必须 >= 1"
    if max_len < 1:
        return False, "default_max_len 必须 >= 1"
    if min_len > max_len:
        return False, "default_min_len 不能大于 default_max_len"

    # max_file_size：整数 MB > 0（设置页以 MB 为单位输入）
    try:
        max_file_size = int(form.get("max_file_size", ""))
    except (TypeError, ValueError):
        return False, "max_file_size 必须是整数（MB）"
    if max_file_size <= 0:
        return False, "max_file_size 必须 > 0（MB）"

    # rate_limit：整数 >= 0（0 表示不限速）
    try:
        rate_limit = int(form.get("rate_limit", ""))
    except (TypeError, ValueError):
        return False, "rate_limit 必须是整数"
    if rate_limit < 0:
        return False, "rate_limit 必须 >= 0"

    return True, None


@settings_bp.route("/settings", methods=["GET"])
def settings_page():
    """渲染设置表单，传入当前配置值（缺省用 DEFAULTS）。

    max_file_size 在 Setting 表中以字节存储，这里转为 MB 供表单显示。
    """
    settings = load_settings()
    settings["max_file_size"] = _bytes_to_mb(settings["max_file_size"])
    return render_template("settings.html", **settings)


@settings_bp.route("/settings", methods=["POST"])
def update_settings():
    """校验表单并写入 Setting 表，成功后 302 重定向到 /settings。

    max_file_size 以 MB 输入，存储时转为字节。
    """
    ok, error = _validate(request.form)
    if not ok:
        # 校验失败：400 + 带错误提示渲染表单（保留用户输入的 MB 值）
        ctx = {key: request.form.get(key, default) for key, default in DEFAULTS.items()}
        ctx["error"] = error
        return render_template("settings.html", **ctx), 400

    # 校验通过：逐项写入 Setting 表；max_file_size 从 MB 转字节
    for key in DEFAULTS:
        if key == "max_file_size":
            set_setting(key, str(_mb_to_bytes(request.form.get(key, ""))))
        else:
            set_setting(key, request.form.get(key, ""))

    return redirect(url_for("settings.settings_page"))
