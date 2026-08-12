"""T8 — 多进程调度 runner 测试。

验证 core.runner.run 在 Windows spawn 多进程下：
- 找到密码时返回正确密码
- 找不到时返回 None 且 tried 耗尽到 total
- cancel_check 触发后提前终止（tried < total）
- progress_cb 收到的 tried 单调非递减
- workers=1 单进程不崩
- 空生成器不崩且返回 None
- workers<1 抛 ValueError

fixture 策略：用 pyzipper 创建 AES 加密 zip（与 core.archive._try_zip 读取方式一致）。
注意：multiprocessing spawn 在 Windows 下要求 worker 函数模块级，故 run 内部使用
模块级 _init_worker / _try_batch（见 core/runner.py）。
"""

import pyzipper
import pytest

from core.runner import run
from core.strategies.base import PasswordGenerator
from core.strategies.brute import BruteForceGenerator


def _make_encrypted_zip(path, password, content=b"hello"):
    """用 pyzipper 创建 AES 加密 zip fixture。

    core.archive._try_zip 用 pyzipper.AESZipFile 读取，故 fixture 也用 AES 加密，
    保证 try_password 能正确验证密码。
    """
    with pyzipper.AESZipFile(
        str(path),
        "w",
        compression=pyzipper.ZIP_DEFLATED,
        encryption=pyzipper.WZ_AES,
    ) as zf:
        zf.setpassword(password.encode())
        zf.writestr("secret.txt", content)


class _EmptyGenerator(PasswordGenerator):
    """空生成器：不产出任何密码，total()=0。"""

    def __iter__(self):
        return iter(())

    def total(self):
        return 0


# ---------- 找到密码 ----------


def test_finds_password(tmp_path):
    """加密 zip 密码 "abc"，BruteForceGenerator("abc",3,3) 应返回 "abc"。

    progress_cb 被调用且 tried 单调非递减，最终 tried <= total(=27)。
    """
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 3, 3)  # total = 3^3 = 27

    progress = []

    def cb(tried, total):
        progress.append(tried)

    result = run(str(p), "zip", gen, workers=2, progress_cb=cb, batch_size=5)

    assert result == "abc"
    # 至少调用过一次进度回调
    assert progress, "progress_cb 应至少被调用一次"
    # tried 单调非递减
    assert all(progress[i] <= progress[i + 1] for i in range(len(progress) - 1))
    # 最终 tried 不超过总数
    assert progress[-1] <= 27


# ---------- 找不到密码 ----------


def test_not_found(tmp_path):
    """加密 zip 密码 "xyz"（不在 charset "abc" 中），应返回 None 且 tried 耗尽到 27。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "xyz")
    gen = BruteForceGenerator("abc", 3, 3)  # total = 27

    progress = []

    def cb(tried, total):
        progress.append(tried)

    result = run(str(p), "zip", gen, workers=2, progress_cb=cb)

    assert result is None
    # 全部尝试完毕，最终 tried == total
    assert progress[-1] == 27


# ---------- 取消 ----------


def test_cancel(tmp_path):
    """cancel_check 在 tried >= 2 后返回 True，应提前终止，tried < total。

    用较大空间 charset="abc" min=1 max=4（total=3+9+27+81=120）确保取消时未跑完。
    密码 "xyz" 不可找到，故 run 返回 None。
    batch_size=1 使进度回调粒度细，cancel_check 能在 tried 达 2 时及时触发。
    """
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "xyz")  # 不可找到，保证返回 None
    gen = BruteForceGenerator("abc", 1, 4)  # total = 120

    state = {"tried": 0}
    progress = []

    def cb(tried, total):
        state["tried"] = tried
        progress.append(tried)

    def cancel_check():
        return state["tried"] >= 2

    result = run(
        str(p),
        "zip",
        gen,
        workers=2,
        progress_cb=cb,
        cancel_check=cancel_check,
        batch_size=1,
    )

    assert result is None
    # 提前终止，未跑完全部
    assert progress[-1] < 120
    # 至少试了 2 个才取消
    assert progress[-1] >= 2


# ---------- 进度回调单调 ----------


def test_progress_monotonic(tmp_path):
    """progress_cb 收到的 tried 序列应单调非递减。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 3, 3)

    progress = []

    def cb(tried, total):
        progress.append(tried)

    run(str(p), "zip", gen, workers=2, progress_cb=cb, batch_size=5)

    assert len(progress) >= 1
    assert all(progress[i] <= progress[i + 1] for i in range(len(progress) - 1))


# ---------- workers=1 单进程 ----------


def test_single_worker(tmp_path):
    """workers=1 单进程也能正常找到密码。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 3, 3)

    result = run(str(p), "zip", gen, workers=1, batch_size=5)

    assert result == "abc"


# ---------- 空生成器 ----------


def test_empty_generator(tmp_path):
    """空生成器（产出 0 个密码）应返回 None 且不崩。

    行为约定：主循环开始前上报一次初始状态 progress_cb(0, total=0)，
    故 progress_cb 至少被调用一次。
    """
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = _EmptyGenerator()

    progress = []

    def cb(tried, total):
        progress.append((tried, total))

    result = run(str(p), "zip", gen, workers=2, progress_cb=cb)

    assert result is None
    # 至少上报一次初始状态 (0, 0)
    assert progress, "空生成器也应至少上报一次初始状态"
    assert progress[-1] == (0, 0)


# ---------- workers < 1 抛异常 ----------


def test_workers_less_than_one_raises(tmp_path):
    """workers < 1 应抛 ValueError。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 3, 3)

    with pytest.raises(ValueError):
        run(str(p), "zip", gen, workers=0)

    with pytest.raises(ValueError):
        run(str(p), "zip", gen, workers=-1)


# ---------- 中断继续：skip 参数 ----------


def test_skip_resumes_from_n_plus_1(tmp_path):
    """skip=N 应跳过前 N 个候选，从第 N+1 个开始尝试。

    场景：charset='abcd' min=1 max=1，4 个候选 a/b/c/d。
    密码设为 'd'（第 4 个），skip=3 后只试 'd'，应找到。
    progress_cb 上报的 tried 应从 skip 起步（3 → 4），而非从 0 重新开始。
    """
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "d")
    gen = BruteForceGenerator("abcd", 1, 1)  # total = 4

    progress = []

    def cb(tried, total):
        progress.append(tried)

    result = run(str(p), "zip", gen, workers=1, progress_cb=cb, skip=3)

    assert result == "d"
    # tried 应从 3 起步（skip 偏移），最终到 4
    assert progress[0] == 3
    assert progress[-1] == 4


def test_skip_zero_equivalent_to_no_skip(tmp_path):
    """skip=0 等价于不跳过，tried 从 0 开始累加。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 3, 3)

    progress = []

    def cb(tried, total):
        progress.append(tried)

    result = run(str(p), "zip", gen, workers=1, progress_cb=cb, skip=0)

    assert result == "abc"
    assert progress[0] == 0


def test_skip_exhausts_generator_returns_none(tmp_path):
    """skip >= total 时无候选可试，应返回 None。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 1, 1)  # total = 3

    progress = []

    def cb(tried, total):
        progress.append(tried)

    result = run(str(p), "zip", gen, workers=1, progress_cb=cb, skip=10)

    assert result is None
    # tried 应等于 skip（无新尝试），total 不变
    assert progress[0] == 10
    assert progress[-1] == 10
