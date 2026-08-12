"""T7 — 掩码密码生成器。

按 hashcat 风格占位符解析掩码字符串，惰性产出所有候选密码组合。

掩码语法（设计 §6.4）：
| 占位符 | 含义     | 字符集                                   |
|--------|----------|------------------------------------------|
| ?l     | 小写字母 | abcdefghijklmnopqrstuvwxyz               |
| ?u     | 大写字母 | ABCDEFGHIJKLMNOPQRSTUVWXYZ               |
| ?d     | 数字     | 0123456789                               |
| ?s     | 特殊符号 | !@#$%^&*()-_=+[]{}|;:,.<>?/              |
| ?a     | 字母数字 | a-z + A-Z + 0-9                          |
| ??     | 转义     | 字面 ?                                   |
| 其他   | 字面量   | 该字符本身                               |

解析模型（设计 §6.3）：将掩码解析为 list[list[str]]，每个位置是该位置的单字符候选列表
（字面字符拆成单元素列表，占位符展开为对应字符集）。再用 itertools.product 做笛卡尔积，
每个组合 join 成一个候选密码。生成过程惰性，避免大空间一次性占内存。
"""

import itertools
from typing import Iterator, List, Optional

from core.strategies.base import PasswordGenerator

# 占位符对应字符集
_LOWER = "abcdefghijklmnopqrstuvwxyz"
_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_DIGIT = "0123456789"
_SPECIAL = "!@#$%^&*()-_=+[]{}|;:,.<>?/"
_ALNUM = _LOWER + _UPPER + _DIGIT

# 占位符 → 字符集映射
_CHARSETS = {
    "l": _LOWER,
    "u": _UPPER,
    "d": _DIGIT,
    "s": _SPECIAL,
    "a": _ALNUM,
}


class MaskGenerator(PasswordGenerator):
    """掩码密码生成器。

    构造时解析 mask 为位置列表，每个位置是单字符候选列表。
    __iter__ 惰性产出笛卡尔积组合而成的候选密码；total() 返回组合总数。
    """

    def __init__(self, mask: str) -> None:
        """解析掩码字符串。

        Args:
            mask: 掩码字符串，如 "pass?d?d"、"?l?d"、"??\\"。

        Raises:
            ValueError: 遇到非法占位符（如 ?x）或末尾孤立 ?。
        """
        self._mask = mask
        self._positions: List[List[str]] = self._parse(mask)

    @staticmethod
    def _parse(mask: str) -> List[List[str]]:
        """从左到右扫描 mask，解析为位置列表。

        每个位置是该位置可选的单字符候选列表：
        - 字面字符 → [该字符]
        - ?l/?u/?d/?s/?a → 对应字符集拆成单字符列表
        - ?? → ['?']
        - 其他 ?x → 抛 ValueError

        Returns:
            位置列表，如 "pass?d?d" → [['p'],['a'],['s'],['s'],['0'..'9'],['0'..'9']]
        """
        positions: List[List[str]] = []
        i = 0
        n = len(mask)
        while i < n:
            ch = mask[i]
            if ch == "?":
                # 需要下一个字符来确定占位符类型
                if i + 1 >= n:
                    raise ValueError("非法掩码占位符: ?（末尾缺少后续字符）")
                nxt = mask[i + 1]
                if nxt == "?":
                    # 转义为字面 ?
                    positions.append(["?"])
                elif nxt in _CHARSETS:
                    # 展开为对应字符集
                    positions.append(list(_CHARSETS[nxt]))
                else:
                    raise ValueError(f"非法掩码占位符: ?{nxt}")
                i += 2
            else:
                # 字面单字符
                positions.append([ch])
                i += 1
        return positions

    def __iter__(self) -> Iterator[str]:
        """惰性产出所有候选密码。

        利用 itertools.product 对位置列表做笛卡尔积，每个组合 join 成密码。
        product 本身是惰性的，配合 yield 实现按需生成，大空间不爆内存。
        """
        for combo in itertools.product(*self._positions):
            yield "".join(combo)

    def total(self) -> Optional[int]:
        """返回候选密码总数。

        各位置候选数连乘；空 mask 时连乘初值 1，与 product() 无参数返回 [()] 一致。
        """
        total = 1
        for pos in self._positions:
            total *= len(pos)
        return total
