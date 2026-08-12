"""runner 限速 (rate_limit) 测试。

验证 _RateLimiter 与 run(rate_limit=N) 的行为：
- rate_limit=0 等价于全速（不 sleep）
- rate_limit>0 时实际耗时不少于「尝试数 / rate_limit」
- 不会改变结果正确性（找到的密码仍正确）
"""

import time

import pyzipper

from core.runner import _RateLimiter, run
from core.strategies.brute import BruteForceGenerator


def _make_encrypted_zip(path, password, content=b"hello"):
    with pyzipper.AESZipFile(
        str(path),
        "w",
        compression=pyzipper.ZIP_DEFLATED,
        encryption=pyzipper.WZ_AES,
    ) as zf:
        zf.setpassword(password.encode())
        zf.writestr("secret.txt", content)


# ---------- _RateLimiter 单元测试 ----------


def test_rate_limiter_zero_rate_no_sleep():
    """rate=0 时 consume 应立即返回（不限速）。"""
    limiter = _RateLimiter(0)
    start = time.monotonic()
    limiter.consume(1000)
    elapsed = time.monotonic() - start
    assert elapsed < 0.05  # 50ms 内，认为没 sleep


def test_rate_limiter_sleeps_when_tokens_insufficient():
    """令牌不足时 consume 应 sleep 补齐。"""
    # rate=100/s，桶初始 100 令牌；消费 200 个应 deficit 100 个，
    # sleep ≈ 1 秒（允许误差 ±0.3s）
    limiter = _RateLimiter(100)
    start = time.monotonic()
    limiter.consume(200)
    elapsed = time.monotonic() - start
    assert 0.7 < elapsed < 1.3


def test_rate_limiter_does_not_sleep_when_bucket_has_tokens():
    """桶内有足够令牌时消费应立即返回。"""
    limiter = _RateLimiter(1000)  # 初始 1000 令牌
    start = time.monotonic()
    limiter.consume(100)  # 桶内充足，不 sleep
    elapsed = time.monotonic() - start
    assert elapsed < 0.05


def test_rate_limiter_refills_over_time():
    """空闲一段时间后令牌应按时间补充（上限为 rate）。"""
    limiter = _RateLimiter(100)
    limiter.consume(100)  # 桶空
    # 空闲 0.1s，应补 10 个令牌
    time.sleep(0.1)
    # 消费 10 个：桶内刚好有 10，不应 sleep
    start = time.monotonic()
    limiter.consume(10)
    elapsed = time.monotonic() - start
    assert elapsed < 0.05


# ---------- run(rate_limit=...) 集成测试 ----------


def test_run_rate_limit_zero_is_unrestricted(tmp_path):
    """rate_limit=0 等价于全速（与不传相同）。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 3, 3)  # 27 个

    result = run(str(p), "zip", gen, workers=2, rate_limit=0)
    assert result == "abc"


def test_run_rate_limit_slows_down_execution(tmp_path):
    """rate_limit>0 时实际耗时应明显长于全速。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "xyz")  # 不存在的密码，跑完全部 27 个
    gen = BruteForceGenerator("abc", 3, 3)  # 27 个

    # 全速基线：27 个密码应在 < 0.5s 内完成
    start = time.monotonic()
    run(str(p), "zip", BruteForceGenerator("abc", 3, 3), workers=1, batch_size=3)
    fast_elapsed = time.monotonic() - start

    # 限速：10/s，27 个至少需 ~2.4s（初始桶 10 个令牌，deficit 17 个，约 1.7s）
    # 实际可能略多，给宽松上限 4s
    start = time.monotonic()
    run(
        str(p),
        "zip",
        BruteForceGenerator("abc", 3, 3),
        workers=1,
        batch_size=3,
        rate_limit=10,
    )
    slow_elapsed = time.monotonic() - start

    assert slow_elapsed > fast_elapsed * 2  # 明显变慢
    assert slow_elapsed >= 1.5  # 至少接近理论下限


def test_run_rate_limit_does_not_affect_correctness(tmp_path):
    """限速状态下仍应正确找到密码。"""
    p = tmp_path / "enc.zip"
    _make_encrypted_zip(p, "abc")
    gen = BruteForceGenerator("abc", 3, 3)

    result = run(
        str(p),
        "zip",
        gen,
        workers=2,
        batch_size=5,
        rate_limit=50,  # 50/s，依然能在 1s 内跑完 27 个
    )
    assert result == "abc"
