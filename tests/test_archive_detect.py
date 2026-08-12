"""T2 — 压缩包格式检测测试。

验证 detect_format 通过读取文件头 magic bytes 正确识别 zip/rar/7z 格式，
并对未知格式、空文件、不存在文件抛出相应异常。
"""

import pytest

from core.archive import detect_format


# 三种格式各自的 magic bytes
ZIP_MAGIC = b"PK\x03\x04"            # 50 4B 03 04
RAR_MAGIC = b"Rar!\x1a\x07"          # 52 61 72 21 1A 07
SEVENZ_MAGIC = b"7z\xbc\xaf\x27\x1c"  # 37 7A BC AF 27 1C


def _write_fixture(path, head_bytes):
    """构造 fixture 文件：写入指定 magic bytes + 10 字节填充。"""
    path.write_bytes(head_bytes + b"\x00" * 10)


def test_detect_zip(tmp_path):
    """匹配 ZIP 头应返回 'zip'。"""
    p = tmp_path / "sample.zip"
    _write_fixture(p, ZIP_MAGIC)
    assert detect_format(str(p)) == "zip"


def test_detect_rar(tmp_path):
    """匹配 RAR 头（前 6 字节 Rar!\\x1a\\x07）应返回 'rar'。"""
    p = tmp_path / "sample.rar"
    _write_fixture(p, RAR_MAGIC)
    assert detect_format(str(p)) == "rar"


def test_detect_7z(tmp_path):
    """匹配 7z 头应返回 '7z'。"""
    p = tmp_path / "sample.7z"
    _write_fixture(p, SEVENZ_MAGIC)
    assert detect_format(str(p)) == "7z"


def test_detect_unknown_header_raises_value_error(tmp_path):
    """未知头（'XXXX' + 填充）应抛出 ValueError。"""
    p = tmp_path / "unknown.bin"
    _write_fixture(p, b"XXXX")
    with pytest.raises(ValueError):
        detect_format(str(p))


def test_detect_empty_file_raises_value_error(tmp_path):
    """空文件应抛出 ValueError（无 magic bytes 可识别）。"""
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    with pytest.raises(ValueError):
        detect_format(str(p))


def test_detect_nonexistent_file_raises_filenotfounderror(tmp_path):
    """不存在的文件应抛出 FileNotFoundError。"""
    p = tmp_path / "no_such_file.zip"
    with pytest.raises(FileNotFoundError):
        detect_format(str(p))
