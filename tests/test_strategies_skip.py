"""Generator skip 方法测试（中断继续支持）。

验证各策略 generator 的 skip(n) 方法：
- skip(0) 等价于不跳过，正常从头产出
- skip(n) 跳过前 n 个候选，第 n+1 个开始产出
- skip 超过总数时产出空
- skip 不影响 total()
"""

import pytest

from core.strategies.brute import BruteForceGenerator
from core.strategies.dictionary import DictionaryGenerator
from core.strategies.mask import MaskGenerator


# ---------- BruteForceGenerator.skip ----------


def test_brute_skip_zero_returns_full_sequence():
    """BruteForceGenerator.skip(0) 等价于不跳过。"""
    gen = BruteForceGenerator("ab", 1, 2)
    skipped = list(gen.skip(0))
    full = list(BruteForceGenerator("ab", 1, 2))
    assert skipped == full


def test_brute_skip_n_starts_from_n_plus_1():
    """BruteForceGenerator.skip(2) 跳过前 2 个，从第 3 个开始产出。"""
    gen = BruteForceGenerator("ab", 1, 2)  # a, b, aa, ab, ba, bb
    skipped = list(gen.skip(2))
    full = list(BruteForceGenerator("ab", 1, 2))
    assert skipped == full[2:]


def test_brute_skip_exceeding_total_returns_empty():
    """BruteForceGenerator.skip(超出总数) 应产出空。"""
    gen = BruteForceGenerator("ab", 1, 2)  # total = 6
    skipped = list(gen.skip(100))
    assert skipped == []


def test_brute_skip_does_not_affect_total():
    """skip 不应影响 total() 返回值。"""
    gen = BruteForceGenerator("ab", 1, 2)
    gen.skip(3)
    assert gen.total() == 6


# ---------- DictionaryGenerator.skip ----------


def test_dictionary_skip_n_starts_from_n_plus_1(tmp_path):
    """DictionaryGenerator.skip(n) 跳过前 n 个，从第 n+1 个开始产出。"""
    dict_path = tmp_path / "dict.txt"
    dict_path.write_text("pw1\npw2\npw3\npw4\n", encoding="utf-8")

    gen = DictionaryGenerator(str(dict_path))
    skipped = list(gen.skip(2))
    assert skipped == ["pw3", "pw4"]


def test_dictionary_skip_zero_returns_full(tmp_path):
    """DictionaryGenerator.skip(0) 等价于不跳过。"""
    dict_path = tmp_path / "dict.txt"
    dict_path.write_text("pw1\npw2\n", encoding="utf-8")

    gen = DictionaryGenerator(str(dict_path))
    skipped = list(gen.skip(0))
    assert skipped == ["pw1", "pw2"]


def test_dictionary_skip_exceeding_total_returns_empty(tmp_path):
    """DictionaryGenerator.skip(超出总数) 应产出空。"""
    dict_path = tmp_path / "dict.txt"
    dict_path.write_text("pw1\npw2\n", encoding="utf-8")

    gen = DictionaryGenerator(str(dict_path))
    skipped = list(gen.skip(100))
    assert skipped == []


# ---------- MaskGenerator.skip ----------


def test_mask_skip_n_starts_from_n_plus_1():
    """MaskGenerator.skip(n) 跳过前 n 个，从第 n+1 个开始产出。"""
    gen = MaskGenerator("?d?d")  # 00..99，共 100 个
    skipped = list(gen.skip(5))
    full = list(MaskGenerator("?d?d"))
    assert skipped == full[5:]


def test_mask_skip_zero_returns_full():
    """MaskGenerator.skip(0) 等价于不跳过。"""
    gen = MaskGenerator("?d")  # 0..9
    skipped = list(gen.skip(0))
    full = list(MaskGenerator("?d"))
    assert skipped == full


def test_mask_skip_exceeding_total_returns_empty():
    """MaskGenerator.skip(超出总数) 应产出空。"""
    gen = MaskGenerator("?d")  # 10 个
    skipped = list(gen.skip(100))
    assert skipped == []


def test_mask_skip_does_not_affect_total():
    """skip 不应影响 total() 返回值。"""
    gen = MaskGenerator("?d?d")  # 100
    gen.skip(50)
    assert gen.total() == 100
