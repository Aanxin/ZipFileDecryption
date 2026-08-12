"""T5 — 暴力枚举密码生成器。

基于 itertools.product 在给定字符集与长度范围内逐长度生成候选密码，
惰性产出（yield），不预先物化整个空间，避免大空间下内存爆炸。

参考设计文档 §6.3。
"""

import itertools
from typing import Iterator, Optional

from core.strategies.base import PasswordGenerator


class BruteForceGenerator(PasswordGenerator):
    """暴力枚举生成器。

    对长度 L 从 min_len 到 max_len（含）逐长度生成，
    每个长度内用 itertools.product(charset, repeat=L) 笛卡尔积，
    并把每个组合 "".join 成密码字符串产出。

    total() = Σ len(charset) ** L  （L ∈ [min_len, max_len]）
    """

    def __init__(self, charset: str, min_len: int, max_len: int) -> None:
        """初始化并校验参数。

        :param charset: 候选字符集合（非空字符串）
        :param min_len: 最小密码长度（>=1）
        :param max_len: 最大密码长度（>=min_len）
        :raises ValueError: charset 非字符串或为空、min_len<1、min_len>max_len
        """
        # charset 必须是非空字符串
        if not isinstance(charset, str) or charset == "":
            raise ValueError("charset 必须是非空字符串")
        # min_len 必须 >= 1
        if min_len < 1:
            raise ValueError("min_len 必须 >= 1")
        # min_len 不能超过 max_len
        if min_len > max_len:
            raise ValueError("min_len 不能大于 max_len")

        self._charset = charset
        self._min_len = min_len
        self._max_len = max_len

    def __iter__(self) -> Iterator[str]:
        """惰性产出候选密码。

        按长度递增顺序，每长度内按 itertools.product 的字典序产出。
        """
        for length in range(self._min_len, self._max_len + 1):
            # product 自身是惰性的，逐组合 join 后 yield
            for combo in itertools.product(self._charset, repeat=length):
                yield "".join(combo)

    def total(self) -> Optional[int]:
        """返回密码总数 = Σ len(charset) ** L。"""
        n = len(self._charset)
        return sum(n ** length for length in range(self._min_len, self._max_len + 1))
