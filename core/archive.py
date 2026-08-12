"""压缩包格式检测模块。

通过读取文件头 magic bytes 识别 zip / rar / 7z 三种常见压缩包格式。
仅读取文件头部字节，不解析压缩包内容，因此不依赖任何解压库。
"""

# 各格式 magic bytes（来自设计文档 §6.1）
# ZIP: 50 4B 03 04
_ZIP_MAGIC = b"PK\x03\x04"
# RAR: 52 61 72 21 1A 07（RAR3 与 RAR5 共同前缀，6 字节即可识别）
_RAR_MAGIC = b"Rar!\x1a\x07"
# 7z: 37 7A BC AF 27 1C
_SEVENZ_MAGIC = b"7z\xbc\xaf\x27\x1c"

# 读取文件头长度：取 8 字节足以覆盖以上所有 magic bytes
_HEADER_LEN = 8


def detect_format(file_path: str) -> str:
    """检测压缩包格式。

    读取文件前 8 字节，与已知 magic bytes 比对，返回格式标识字符串。

    Args:
        file_path: 压缩包文件路径。

    Returns:
        格式标识：``"zip"`` / ``"rar"`` / ``"7z"``。

    Raises:
        FileNotFoundError: 文件不存在。
        ValueError: 文件头不匹配任何已知压缩包格式（含空文件）。
    """
    # 文件不存在时抛出 FileNotFoundError
    with open(file_path, "rb") as f:
        header = f.read(_HEADER_LEN)

    # 空文件或头部过短，无法识别为已知格式 → ValueError
    if not header:
        raise ValueError(f"无法识别的压缩包格式: {file_path}")

    # 比对 magic bytes（startswith 兼容 header 长于 magic 的情形）
    if header.startswith(_ZIP_MAGIC):
        return "zip"
    if header.startswith(_RAR_MAGIC):
        return "rar"
    if header.startswith(_SEVENZ_MAGIC):
        return "7z"

    # 都不匹配
    raise ValueError(f"无法识别的压缩包格式: {file_path}")


def try_password(file_path: str, fmt: str, password: str) -> bool:
    """尝试用给定密码解压压缩包，验证密码是否正确。

    对 zip/rar/7z 三种格式统一封装：密码正确返回 True，密码错误或解压失败
    返回 False（捕获异常，不抛出给调用方）。未知格式抛 ValueError。

    Args:
        file_path: 压缩包文件路径。
        fmt: 格式标识，``"zip"`` / ``"rar"`` / ``"7z"``。
        password: 待验证的密码（明文）。

    Returns:
        密码正确返回 True，密码错误或解压失败返回 False。

    Raises:
        ValueError: ``fmt`` 不在支持列表中。
    """
    # 按格式分发到对应实现；各实现惰性导入所需库，避免无相关库时影响模块加载
    if fmt == "zip":
        return _try_zip(file_path, password)
    if fmt == "rar":
        return _try_rar(file_path, password)
    if fmt == "7z":
        return _try_7z(file_path, password)
    # 未知格式 → 抛 ValueError（此为唯一抛异常的情形）
    raise ValueError(f"不支持的格式: {fmt}")


def _try_zip(file_path: str, password: str) -> bool:
    """zip 密码验证。

    使用 pyzipper.AESZipFile 读取（pyzipper.AESZipFile 是 zipfile.ZipFile 的
    子类，同时支持传统 ZipCrypto 与 AES 加密；标准库 zipfile 无法解密 AES，
    而 fixture 由 pyzipper 创建为 AES 加密，故此处用 pyzipper 读取）。

    流程：遍历 infolist 找首个加密条目（flag_bits & 0x1 为真表示加密）→
    setpassword → read 触发解密验证。无加密条目则视为无密码可破，返回 True。
    """
    import zlib
    import zipfile

    import pyzipper

    try:
        with pyzipper.AESZipFile(file_path) as zf:
            # 找首个加密条目
            target = None
            for info in zf.infolist():
                if info.flag_bits & 0x1:
                    target = info
                    break
            # 文件内无加密条目 → 无密码可破，直接成功
            if target is None:
                return True
            zf.setpassword(password.encode())
            zf.read(target.filename)  # 触发解密验证
        return True
    except (RuntimeError, zipfile.BadZipFile, pyzipper.BadZipFile, zlib.error):
        # 密码错误通常抛 RuntimeError；坏文件抛 BadZipFile；解压数据错抛 zlib.error
        return False
    except Exception:
        # 兜底：任何未预期异常都视为密码错误/解压失败，不抛出
        return False


def _try_rar(file_path: str, password: str) -> bool:
    """rar 密码验证：setpassword + testrar。

    依赖系统 unrar 命令；环境无 unrar 时 rarfile 会在调用时抛异常，
    被兜底捕获返回 False。
    """
    import rarfile

    try:
        with rarfile.RarFile(file_path) as rf:
            rf.setpassword(password)
            rf.testrar()  # 校验所有条目解压完整性
        return True
    except (rarfile.RarWrongPassword, rarfile.RarCRCError, rarfile.BadRarFile):
        # 密码错误 / CRC 校验失败 / 坏 rar
        return False
    except Exception:
        # 兜底：包括无 unrar 工具等情形
        return False


def _try_7z(file_path: str, password: str) -> bool:
    """7z 密码验证：构造时传 password + testzip。"""
    import lzma

    import py7zr

    try:
        with py7zr.SevenZipFile(file_path, mode="r", password=password) as z:
            z.testzip()  # 触发解密验证
        return True
    except (
        py7zr.PasswordRequired,
        py7zr.UnsupportedCompressionMethodError,
        py7zr.Bad7zFile,
        lzma.LZMAError,
    ):
        # 缺密码 / 不支持的压缩方法 / 坏 7z / LZMA 解码错（密码错误常表现为 LZMAError）
        return False
    except Exception:
        # 兜底
        return False
