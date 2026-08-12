"""T4 — 密码生成器抽象基类测试。

验证 PasswordGenerator 作为 ABC 的契约：
- 直接实例化抽象基类抛 TypeError
- 子类实现 __iter__ 与 total() 后可正常实例化与迭代
- total() 允许返回 None（表示总数未知或过大，如无界暴力）
"""

import pytest

from core.strategies.base import PasswordGenerator


class _DummyGenerator(PasswordGenerator):
    """最小可实例化子类：固定产出 3 个密码。"""

    _PASSWORDS = ("123", "abc", "pwd")

    def __iter__(self):
        """按固定顺序产出候选密码。"""
        for pwd in self._PASSWORDS:
            yield pwd

    def total(self):
        """返回密码总数（固定 3）。"""
        return 3


class _UnboundedGenerator(PasswordGenerator):
    """模拟无界生成器：total() 返回 None。"""

    def __iter__(self):
        """无限产出同一个密码（仅用于测试接口，不会真正消费）。"""
        while True:
            yield "x"

    def total(self):
        """无界 → None。"""
        return None


def test_abstract_class_cannot_be_instantiated():
    """抽象基类直接实例化应抛 TypeError。"""
    with pytest.raises(TypeError):
        PasswordGenerator()


def test_subclass_can_be_instantiated():
    """实现全部抽象方法后子类可正常实例化。"""
    gen = _DummyGenerator()
    assert isinstance(gen, PasswordGenerator)


def test_subclass_is_iterable():
    """子类实例应可迭代并按序产出全部候选密码。"""
    gen = _DummyGenerator()
    result = list(gen)
    assert result == ["123", "abc", "pwd"]


def test_subclass_total_returns_count():
    """子类 total() 应返回密码总数 3。"""
    gen = _DummyGenerator()
    assert gen.total() == 3


def test_subclass_total_can_be_none():
    """total() 允许返回 None，表示总数未知或过大。"""
    gen = _UnboundedGenerator()
    assert gen.total() is None
