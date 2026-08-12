"""密码破解调度 runner。

基于 concurrent.futures.ThreadPoolExecutor（线程池）并行尝试候选密码：
- 主线程将生成器按 batch_size 惰性切片为批次（不一次性物化整个空间）
- 把批次分发给 worker 线程
- 通过 threading.Event 停止信号在「找到密码」或「取消」时通知所有 worker 提前退出
- 支持进度回调 progress_cb(tried, total) 与取消回调 cancel_check()

为何用线程而非多进程：
- try_password 的核心是 C 扩展解压（zipfile/pyzipper/rarfile/py7zr），
  这些操作会释放 GIL，线程并行仍能获得真实加速。
- 线程共享内存，模块级全局即可传递上下文，无需 multiprocessing 的 pickle/initializer。
"""

import itertools
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from typing import Callable, Optional

from core.strategies.base import PasswordGenerator


class _RateLimiter:
    """令牌桶限速器：保证平均尝试速率不超过 rate_per_sec。

    初始令牌桶满（= rate_per_sec 个令牌）；每消费 n 个令牌，桶内不足时
    按 deficit / rate 算出需等待的时间并 sleep。空闲期间按时间比例补令牌，
    上限为 rate_per_sec，避免长时间空闲后一次性放行超过限制的请求。
    """

    def __init__(self, rate_per_sec: int):
        self.rate = float(rate_per_sec)
        # 初始满桶，允许任务起步时立刻全速（但不超过 rate）
        self.tokens = float(rate_per_sec)
        self.last_refill = time.monotonic()

    def consume(self, n: int) -> None:
        """消费 n 个令牌；不足则 sleep 等待补足。"""
        if n <= 0 or self.rate <= 0:
            return
        # 按已过时间补充令牌（上限为 rate，防止累积超额）
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.rate, self.tokens + elapsed * self.rate)
        self.last_refill = now

        # 令牌不足：sleep 等补齐
        if self.tokens < n:
            deficit = n - self.tokens
            time.sleep(deficit / self.rate)
            # 醒来后令牌刚好补足本次消费，归零并刷新时间
            self.tokens = 0.0
            self.last_refill = time.monotonic()
        else:
            self.tokens -= n


def _batched(gen, n):
    """从生成器惰性取 n 个为一批，yield list。最后一批可能不足 n。

    内部对 gen 调用一次 iter() 取得迭代器，后续每次 islice 都推进同一迭代器，
    避免对可迭代对象（如 BruteForceGenerator）重复 iter() 导致每次从头开始。
    不对整个生成器 list() 物化，保持惰性以支持大空间。
    """
    it = iter(gen)
    while True:
        batch = list(itertools.islice(it, n))
        if not batch:
            return
        yield batch


# ---------- worker 线程相关 ----------

# 线程级共享状态：由 run() 在提交任务前设置，worker 线程读取。
# ThreadPoolExecutor 的 worker 线程共享主进程内存，无需 pickle / initializer。
_FILE_PATH = None
_FMT = None
_STOP_EVENT = None
_LOCAL = threading.local()


def _set_worker_context(file_path, fmt, stop_event):
    """设置所有 worker 线程共享的上下文（在提交批次前调用一次）。

    线程共享同一进程地址空间，模块级全局对所有线程可见，
    无需 multiprocessing 的 initializer 机制。
    """
    global _FILE_PATH, _FMT, _STOP_EVENT
    _FILE_PATH = file_path
    _FMT = fmt
    _STOP_EVENT = stop_event


def _try_batch(passwords_batch):
    """worker 线程函数：尝试一批候选密码，返回 (tried_count, found_or_None)。

    passwords_batch 是主线程 islice 切出的 list[str]。
    每个密码调用 core.archive.try_password 验证：
    - 开始前 / 每次循环检查共享 stop_event，已被其它线程或主线程置位则提前退出
    - 命中密码则置 stop_event 通知其它线程与主线程，并记录该密码返回
    try_password 内惰性导入 pyzipper/rarfile/py7zr；本函数亦惰性导入 try_password。
    """
    from core.archive import try_password

    tried = 0
    found = None
    for pw in passwords_batch:
        # 其它线程或主线程已要求停止 → 本批不再尝试
        if _STOP_EVENT.is_set():
            break
        tried += 1
        if try_password(_FILE_PATH, _FMT, pw):
            found = pw
            # 通知其它线程与主线程停止
            _STOP_EVENT.set()
            break
    return (tried, found)


# ---------- 主调度入口 ----------


def run(
    file_path: str,
    fmt: str,
    generator: PasswordGenerator,
    workers: int,
    progress_cb: Optional[Callable[[int, Optional[int]], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    batch_size: int = 1000,
    skip: int = 0,
    rate_limit: int = 0,
) -> Optional[str]:
    """多线程尝试所有候选密码，返回找到的密码或 None。

    Args:
        file_path: 压缩包文件路径。
        fmt: 格式标识（zip/rar/7z）。
        generator: 密码生成器（实现 __iter__ 与 total() 与 skip(n)）。
        workers: 并行线程数，必须 >= 1，否则抛 ValueError。
        progress_cb: 进度回调 callable(tried, total)，tried 已尝试数、total 总数或 None。
        cancel_check: 取消回调 callable() -> bool，返回 True 表示应取消。
        batch_size: 每批切片大小，默认 1000。
        skip: 跳过前 skip 个候选（用于中断继续），默认 0。progress_cb 上报的
              tried 从 skip 起步累加。
        rate_limit: 每秒最大尝试密码数，0 表示不限速（全速运行）。
                    大于 0 时用令牌桶限速，CPU 占用随之降低。

    Returns:
        找到的密码字符串，或 None（未找到 / 被取消 / 空生成器）。

    Raises:
        ValueError: workers < 1。
    """
    # workers 必须 >= 1，否则无意义
    if workers < 1:
        raise ValueError("workers 必须 >= 1")

    # 设置 worker 线程共享上下文
    stop_event = threading.Event()
    _set_worker_context(file_path, fmt, stop_event)

    # 限速器：rate_limit > 0 时启用令牌桶；0 表示全速
    limiter = _RateLimiter(rate_limit) if rate_limit > 0 else None

    total = generator.total()
    # tried 从 skip 起步（中断继续：已试过前 skip 个）
    tried = skip
    found = None

    # 主循环开始前上报一次初始状态，保证至少一次进度回调
    if progress_cb is not None:
        progress_cb(tried, total)

    # 中断继续：从 generator.skip(skip) 取剩余候选，不重新从头迭代
    remaining = generator.skip(skip) if skip > 0 else iter(generator)
    # 惰性批次切片：_batched 内部用 islice 推进同一迭代器，不物化整个空间
    batch_iter = _batched(remaining, batch_size)

    # 有界提交：同时在途的 future 数量上限 = workers * 2（至少 2）。
    # 避免对大搜索空间（如 46^6 ≈ 95 亿）一次性提交全部批次导致 OOM。
    # 主线程提交 max_pending 批后等待部分完成，再补充新批次，形成流水线。
    max_pending = max(workers * 2, 2)

    # ThreadPoolExecutor：线程共享内存，无需 pickle/initializer
    executor = ThreadPoolExecutor(max_workers=workers)
    pending = set()
    try:
        # 预提交初始批次（最多 max_pending 个）
        for _ in range(max_pending):
            try:
                batch = next(batch_iter)
            except StopIteration:
                break
            pending.add(executor.submit(_try_batch, batch))

        while pending:
            # 等待至少一个 future 完成，返回 (done, not_done)
            done, pending = wait(pending, return_when=FIRST_COMPLETED)

            for future in done:
                batch_tried, batch_found = future.result()
                tried += batch_tried

                if batch_found is not None and found is None:
                    found = batch_found
                    stop_event.set()

                # 限速：每完成一批消费对应令牌；不足则 sleep 等待补齐。
                # 放在 batch 完成后而非每条密码上，避免频繁 sleep 增加开销。
                # 已找到密码 / 已取消时无需再限速（直接进入终止分支）。
                if limiter is not None and found is None and batch_tried > 0:
                    # 检查取消信号：取消时不 sleep，避免拖长取消响应
                    if cancel_check is None or not cancel_check():
                        limiter.consume(batch_tried)

                # 累计 tried 后上报进度
                if progress_cb is not None:
                    progress_cb(tried, total)

                # 取消检查：用户取消 → 置 stop_event，并优先于 found 判定。
                # 即使本批刚找到密码，只要取消信号已触发，也视为已取消（丢弃 found）。
                if cancel_check is not None and cancel_check():
                    stop_event.set()
                    found = None
                    break

                # 找到密码 → 终止。不再处理剩余 future。
                if found is not None:
                    break

            if stop_event.is_set():
                break

            # 补充新批次，维持 max_pending 个在途 future
            while len(pending) < max_pending:
                try:
                    batch = next(batch_iter)
                except StopIteration:
                    break
                pending.add(executor.submit(_try_batch, batch))
    finally:
        # 无论正常结束、找到、取消、异常，都关闭线程池（取消未完成的 future）
        executor.shutdown(wait=False, cancel_futures=True)
    return found
