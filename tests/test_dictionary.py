"""T6 — 字典密码生成器测试。

验证 DictionaryGenerator(PasswordGenerator) 的契约（设计 §6.3）：
- 逐行读取字典文件，去重（保留首次出现顺序）
- 去除行尾换行符（\n 与 \r\n）
- 跳过空行
- 惰性产出（yield），不一次性加载全文件
- total() == 去重后非空行数
- 文件不存在 → FileNotFoundError
- UTF-8 编码、errors='ignore' 容错
"""

import itertools

import pytest

from core.strategies.base import PasswordGenerator
from core.strategies.dictionary import DictionaryGenerator


def test_is_password_generator_subclass():
    """DictionaryGenerator 应是 PasswordGenerator 的子类。"""
    assert issubclass(DictionaryGenerator, PasswordGenerator)


def test_dedup_preserve_order_and_skip_empty(tmp_path):
    """含重复行与空行的字典：去重保序、跳过空行。"""
    p = tmp_path / "dict.txt"
    p.write_text("123\nabc\n123\n\nabc\n", encoding="utf-8")
    gen = DictionaryGenerator(str(p))
    assert list(gen) == ["123", "abc"]
    assert gen.total() == 2


def test_single_line_without_newline(tmp_path):
    """字典仅一行且无行尾换行：产出该行，total==1。"""
    p = tmp_path / "one.txt"
    p.write_text("solo", encoding="utf-8")
    gen = DictionaryGenerator(str(p))
    assert list(gen) == ["solo"]
    assert gen.total() == 1


def test_empty_file(tmp_path):
    """空字典文件：迭代无产出，total==0。"""
    p = tmp_path / "empty.txt"
    p.write_text("", encoding="utf-8")
    gen = DictionaryGenerator(str(p))
    assert list(gen) == []
    assert gen.total() == 0


def test_only_blank_lines(tmp_path):
    """仅含空行的字典：迭代无产出，total==0。"""
    p = tmp_path / "blanks.txt"
    p.write_text("\n\n\n", encoding="utf-8")
    gen = DictionaryGenerator(str(p))
    assert list(gen) == []
    assert gen.total() == 0


def test_file_not_found_raises():
    """文件不存在应抛 FileNotFoundError。"""
    gen = DictionaryGenerator("definitely_does_not_exist_xyz.txt")
    with pytest.raises(FileNotFoundError):
        list(gen)
    # total() 同样应抛 FileNotFoundError
    gen2 = DictionaryGenerator("definitely_does_not_exist_xyz.txt")
    with pytest.raises(FileNotFoundError):
        gen2.total()


def test_crlf_newline_no_residual_cr(tmp_path):
    """CRLF 换行正确处理，产出的密码不残留 \\r。"""
    p = tmp_path / "crlf.txt"
    # 以二进制写入，确保行尾确为 \r\n
    p.write_bytes(b"x\r\ny\r\nz\r\n")
    gen = DictionaryGenerator(str(p))
    result = list(gen)
    assert result == ["x", "y", "z"]
    for pwd in result:
        assert "\r" not in pwd
    assert gen.total() == 3


def test_crlf_dedup(tmp_path):
    """CRLF 换行下重复行同样去重。"""
    p = tmp_path / "crlf_dup.txt"
    p.write_bytes(b"a\r\nb\r\na\r\n\r\nb\r\n")
    gen = DictionaryGenerator(str(p))
    assert list(gen) == ["a", "b"]
    assert gen.total() == 2


def test_utf8_ignore_invalid_bytes(tmp_path):
    """非法 UTF-8 字节用 errors='ignore' 容错，不抛异常。"""
    p = tmp_path / "bad.txt"
    # 合法行 "abc" + 非法字节 + 合法行 "def"
    p.write_bytes(b"abc\n\xff\xfe\ndef\n")
    gen = DictionaryGenerator(str(p))
    result = list(gen)
    # "abc" 与 "def" 一定在；非法字节行容错后内容不固定，但不应抛异常
    assert "abc" in result
    assert "def" in result
    assert "abc" == result[0]
    assert "def" == result[-1]


def test_large_dict_lazy(tmp_path):
    """大字典惰性：写 100000 行，islice 取前 5 个不爆内存。"""
    p = tmp_path / "big.txt"
    with open(p, "w", encoding="utf-8") as f:
        for i in range(100000):
            f.write(f"pwd{i:05d}\n")
    gen = DictionaryGenerator(str(p))
    first5 = list(itertools.islice(gen, 5))
    assert first5 == ["pwd00000", "pwd00001", "pwd00002", "pwd00003", "pwd00004"]
    # total() 仍为完整去重行数
    assert gen.total() == 100000


def test_iter_returns_generator(tmp_path):
    """__iter__ 应返回生成器（惰性），而非一次性列表。"""
    p = tmp_path / "g.txt"
    p.write_text("a\nb\nc\n", encoding="utf-8")
    gen = DictionaryGenerator(str(p))
    it = iter(gen)
    # 生成器对象具备 __next__，证明惰性
    assert hasattr(it, "__next__")
    assert next(it) == "a"
    assert next(it) == "b"


def test_total_independent_of_iter(tmp_path):
    """total() 独立扫描，不依赖 __iter__ 是否已消费。"""
    p = tmp_path / "ind.txt"
    p.write_text("x\ny\nx\nz\n", encoding="utf-8")
    gen = DictionaryGenerator(str(p))
    # 先取 total（未消费 __iter__）
    assert gen.total() == 3
    # 再迭代仍能完整产出
    assert list(gen) == ["x", "y", "z"]
