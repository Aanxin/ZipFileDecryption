"""T3 — 统一密码尝试接口 try_password 测试。

验证 try_password(file_path, fmt, password) 对 zip/rar/7z 三种格式：
- 正确密码返回 True
- 错误密码返回 False（不抛异常）
- 未知 fmt 抛 ValueError

fixture 策略（环境受限）：
- zip：用 pyzipper 动态创建 AES 加密 zip
- 7z：用 py7zr 动态创建加密 7z
- rar：Python 无法造 rar，尝试系统 rar 命令；不可用则 skip（保留测试代码）
"""

import shutil
import subprocess

import pytest

from core.archive import try_password

# 所有 fixture 共用的正确密码
_PASSWORD = "secret123"


def _make_zip_fixture(path, password):
    """用 pyzipper 创建 AES 加密 zip fixture。"""
    import pyzipper

    with pyzipper.AESZipFile(
        str(path),
        "w",
        compression=pyzipper.ZIP_DEFLATED,
        encryption=pyzipper.WZ_AES,
    ) as zf:
        zf.setpassword(password.encode())
        zf.writestr("a.txt", b"hello world")


def _make_7z_fixture(path, password):
    """用 py7zr 创建加密 7z fixture。"""
    import py7zr

    with py7zr.SevenZipFile(str(path), "w", password=password) as z:
        z.writestr(b"hello world", "a.txt")


def _make_rar_fixture(path, password):
    """尝试用系统 rar 命令创建加密 rar fixture；不可用则 skip。

    Python 生态无纯 Python 的 rar 写入器，必须依赖外部 rar 命令。
    若环境无该命令，跳过测试但保留代码以便有环境时运行。
    """
    # 确保 rarfile 模块可导入
    pytest.importorskip("rarfile")
    # 仅 rar 命令可创建 rar；unrar 只能解压
    rar_cmd = shutil.which("rar")
    if rar_cmd is None:
        pytest.skip("rar 工具不可用，跳过")
    src = path.parent / "src.txt"
    src.write_bytes(b"hello world")
    try:
        subprocess.run(
            [rar_cmd, "a", f"-p{password}", "-ep", str(path), str(src)],
            check=True,
            capture_output=True,
        )
    except Exception:
        pytest.skip("rar 创建失败，跳过")
    finally:
        if src.exists():
            src.unlink()


# ---------- zip ----------

def test_zip_correct_password(tmp_path):
    """zip 正确密码应返回 True。"""
    p = tmp_path / "sample.zip"
    _make_zip_fixture(p, _PASSWORD)
    assert try_password(str(p), "zip", _PASSWORD) is True


def test_zip_wrong_password(tmp_path):
    """zip 错误密码应返回 False（不抛异常）。"""
    p = tmp_path / "sample.zip"
    _make_zip_fixture(p, _PASSWORD)
    assert try_password(str(p), "zip", "wrongpassword") is False


# ---------- 7z ----------

def test_7z_correct_password(tmp_path):
    """7z 正确密码应返回 True。"""
    p = tmp_path / "sample.7z"
    _make_7z_fixture(p, _PASSWORD)
    assert try_password(str(p), "7z", _PASSWORD) is True


def test_7z_wrong_password(tmp_path):
    """7z 错误密码应返回 False（不抛异常）。"""
    p = tmp_path / "sample.7z"
    _make_7z_fixture(p, _PASSWORD)
    assert try_password(str(p), "7z", "wrongpassword") is False


# ---------- rar ----------

def test_rar_correct_password(tmp_path):
    """rar 正确密码应返回 True（环境无 rar 工具则 skip）。"""
    p = tmp_path / "sample.rar"
    _make_rar_fixture(p, _PASSWORD)
    assert try_password(str(p), "rar", _PASSWORD) is True


def test_rar_wrong_password(tmp_path):
    """rar 错误密码应返回 False（环境无 rar 工具则 skip）。"""
    p = tmp_path / "sample.rar"
    _make_rar_fixture(p, _PASSWORD)
    assert try_password(str(p), "rar", "wrongpassword") is False


# ---------- 未知格式 ----------

def test_unknown_format_raises_value_error(tmp_path):
    """未知 fmt（如 'tar'）应抛 ValueError。"""
    p = tmp_path / "sample.tar"
    p.write_bytes(b"\x00" * 10)
    with pytest.raises(ValueError):
        try_password(str(p), "tar", _PASSWORD)
