"""T7 — 掩码密码生成器测试。

验证 MaskGenerator(mask) 按 hashcat 风格占位符解析掩码并惰性产出候选密码：
- 占位符 ?l/?u/?d/?s/?a 分别对应小写/大写/数字/特殊/字母数字字符集
- 普通字符作为字面量
- ?? 转义为字面 ?
- 非法占位符抛 ValueError
- 空 mask 产出单个空字符串，total==1
- 大空间场景下惰性产出，islice 取少量不爆内存

参考设计文档 §6.3 §6.4。
"""

from itertools import islice

import pytest

from core.strategies.mask import MaskGenerator


def test_literal_plus_digit_placeholder():
    """`a?d` 应产出 a0..a9 共 10 个，total==10。"""
    gen = MaskGenerator("a?d")
    result = list(gen)
    assert result == [f"a{i}" for i in range(10)]
    assert gen.total() == 10


def test_lower_digit_combination():
    """`?l?d` 应产出 26*10=260 个，首末分别为 a0、z9。"""
    gen = MaskGenerator("?l?d")
    result = list(gen)
    assert len(result) == 260
    assert result[0] == "a0"
    assert result[-1] == "z9"
    assert gen.total() == 260


def test_literal_prefix_with_two_digits():
    """`pass?d?d` 应产出 pass00..pass99 共 100 个，total==100。"""
    gen = MaskGenerator("pass?d?d")
    result = list(gen)
    assert len(result) == 100
    assert result[0] == "pass00"
    assert result[-1] == "pass99"
    assert gen.total() == 100


def test_escape_question_mark():
    """`??` 转义为字面 ?，产出单个 "?"，total==1。"""
    gen = MaskGenerator("??")
    result = list(gen)
    assert result == ["?"]
    assert gen.total() == 1


def test_pure_literal():
    """`abc` 全字面量，产出单个 "abc"，total==1。"""
    gen = MaskGenerator("abc")
    result = list(gen)
    assert result == ["abc"]
    assert gen.total() == 1


def test_empty_mask():
    """空 mask 产出单个空字符串，total==1。"""
    gen = MaskGenerator("")
    result = list(gen)
    assert result == [""]
    assert gen.total() == 1


def test_invalid_placeholder_raises():
    """非法占位符 ?x 应抛 ValueError。"""
    with pytest.raises(ValueError):
        MaskGenerator("?x")


def test_single_lower_placeholder_total():
    """`?l` 字符集大小为 26，total==26。"""
    gen = MaskGenerator("?l")
    assert gen.total() == 26
    assert len(list(gen)) == 26


def test_large_space_is_lazy():
    """`?a?a?a?a` 空间巨大（62^4），用 islice 取前 5 不应爆内存也不全量生成。"""
    gen = MaskGenerator("?a?a?a?a")
    # 仅消费前 5 个，验证惰性
    first_five = list(islice(gen, 5))
    assert len(first_five) == 5
    # total 仍可正确计算
    assert gen.total() == 62 ** 4


def test_is_password_generator_subclass():
    """MaskGenerator 应是 PasswordGenerator 的子类。"""
    from core.strategies.base import PasswordGenerator

    gen = MaskGenerator("?d")
    assert isinstance(gen, PasswordGenerator)
