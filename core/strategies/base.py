"""密码生成器抽象基类。

定义所有具体破解策略（暴力/字典/掩码）的统一接口：
- __iter__: 惰性产出候选密码字符串，避免一次性生成全量占用内存
- total(): 返回密码总数；None 表示未知或过大（如无界暴力枚举）
- skip(n): 跳过前 n 个候选，返回新的迭代器（用于中断继续）
"""

from abc import ABC, abstractmethod
from typing import Iterator, Optional


class PasswordGenerator(ABC):
    """密码生成器抽象基类。"""

    @abstractmethod
    def __iter__(self) -> Iterator[str]:
        """产出候选密码。"""

    @abstractmethod
    def total(self) -> Optional[int]:
        """返回密码总数；None 表示未知或过大。"""

    def skip(self, n: int) -> Iterator[str]:
        """跳过前 n 个候选，返回从第 n+1 个开始的迭代器。

        默认实现用 itertools.islice 包装 __iter__。
        子类可重写以提供更高效的 O(1) 跳过（如基于索引计算）。

        Args:
            n: 要跳过的候选数，必须 >= 0。

        Returns:
            从第 n+1 个候选开始的迭代器。n >= total() 时返回空迭代器。
        """
        import itertools

        if n < 0:
            raise ValueError("skip 数必须 >= 0")
        return itertools.islice(iter(self), n, None)
