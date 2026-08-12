"""T6 — 字典密码生成器。

逐行读取字典文件产出候选密码（设计 §6.3）：
- 去重（保留首次出现顺序）
- 去除行尾换行符（\\n 与 \\r\\n）
- 跳过空行（去除换行后为空的行不计入、不产出）
- 惰性产出（yield），不一次性加载全文件
- total() 独立扫一遍文件计算去重后非空行数（不物化全部，只计数）

文件不存在 → open 自然抛 FileNotFoundError。
采用 UTF-8 编码读取，errors='ignore' 容错非法字节。
"""

from typing import Iterator, Optional

from core.strategies.base import PasswordGenerator


class DictionaryGenerator(PasswordGenerator):
    """字典生成器：逐行读取字典文件，去重去换行后惰性产出候选密码。"""

    def __init__(self, path: str):
        """记录字典文件路径。

        不在构造时扫描文件，保持惰性；total() 与 __iter__ 各自独立扫描。
        大字典下扫两遍可接受，换取内存惰性。
        """
        self._path = path

    def _iter_unique_lines(self) -> Iterator[str]:
        """逐行读、去换行、跳空行、去重保序地 yield 密码。"""
        seen = set()
        # UTF-8 读取，errors='ignore' 容错非法字节
        with open(self._path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                # 去除行尾换行符（\n 与 \r\n）；
                # rstrip("\r\n") 同时兜底文本模式下可能残留的 \r
                pwd = line.rstrip("\r\n")
                if not pwd:
                    # 空行跳过
                    continue
                if pwd in seen:
                    # 重复跳过（保留首次出现顺序）
                    continue
                seen.add(pwd)
                yield pwd

    def __iter__(self) -> Iterator[str]:
        """惰性产出候选密码。"""
        return self._iter_unique_lines()

    def total(self) -> Optional[int]:
        """返回去重后非空行数；独立扫一遍文件计算（不物化全部，只计数）。"""
        count = 0
        # 复用同一去重逻辑，仅计数不产出
        for _ in self._iter_unique_lines():
            count += 1
        return count
