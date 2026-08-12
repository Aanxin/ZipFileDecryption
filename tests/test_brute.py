"""T5 — 暴力枚举密码生成器测试。

验证 BruteForceGenerator 的契约（参考设计 §6.3）：
- 按长度从 min_len 到 max_len 逐长度生成，每长度内按 itertools.product 字典序产出
- total() = Σ len(charset) ** L
- 参数校验：min_len<1、min_len>max_len、charset 空/非 str 均抛 ValueError
- 惰性：大空间不预先物化，可安全取前若干个
"""

import itertools

import pytest

from core.strategies.base import PasswordGenerator
from core.strategies.brute import BruteForceGenerator


def test_is_password_generator_subclass():
    """BruteForceGenerator 应是 PasswordGenerator 的子类。"""
    assert issubclass(BruteForceGenerator, PasswordGenerator)


def test_iteration_order_ab_len_1_to_2():
    """charset='ab', min=1, max=2 应按序产出 a,b,aa,ab,ba,bb。"""
    gen = BruteForceGenerator("ab", 1, 2)
    result = list(gen)
    assert result == ["a", "b", "aa", "ab", "ba", "bb"]


def test_total_ab_len_1_to_2():
    """charset='ab', min=1, max=2 的 total() 应为 2 + 4 = 6。"""
    gen = BruteForceGenerator("ab", 1, 2)
    assert gen.total() == 6


def test_abc_len_3_to_3_yields_27():
    """charset='abc', min=max=3 应产出 27 个长度为 3 的串。"""
    gen = BruteForceGenerator("abc", 3, 3)
    result = list(gen)
    assert len(result) == 27
    # 全部长度为 3
    assert all(len(p) == 3 for p in result)
    # 无重复
    assert len(set(result)) == 27


def test_abc_len_3_total_is_27():
    """charset='abc', min=max=3 的 total() 应为 3**3 = 27。"""
    gen = BruteForceGenerator("abc", 3, 3)
    assert gen.total() == 27


def test_iterable_is_lazy_for_large_space():
    """charset='ab', min=1, max=20 空间巨大，取前 5 个不应 OOM。"""
    gen = BruteForceGenerator("ab", 1, 20)
    # 总数极大，但取前 5 个必须即时返回且不预先物化
    first5 = list(itertools.islice(gen, 5))
    assert first5 == ["a", "b", "aa", "ab", "ba"]


def test_min_len_below_one_raises():
    """min_len < 1 应抛 ValueError。"""
    with pytest.raises(ValueError):
        BruteForceGenerator("ab", 0, 2)


def test_min_len_greater_than_max_raises():
    """min_len > max_len 应抛 ValueError。"""
    with pytest.raises(ValueError):
        BruteForceGenerator("ab", 3, 2)


def test_empty_charset_raises():
    """空 charset 应抛 ValueError。"""
    with pytest.raises(ValueError):
        BruteForceGenerator("", 1, 2)


def test_non_str_charset_raises():
    """非 str 类型的 charset 应抛 ValueError。"""
    with pytest.raises(ValueError):
        BruteForceGenerator(["a", "b"], 1, 2)  # type: ignore[arg-type]


def test_iterable_can_be_consumed_as_iterator():
    """生成器实例本身应可直接作为迭代器消费（实现 __iter__）。"""
    gen = BruteForceGenerator("a", 1, 1)
    # 直接对实例使用 next(iter(...)) 应得到首个密码
    assert next(iter(gen)) == "a"
