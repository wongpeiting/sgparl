from newsroom.ratelimit import RateLimiter


def test_allows_up_to_limit_then_blocks():
    t = [0.0]
    rl = RateLimiter(limit=2, window_seconds=60, now=lambda: t[0])
    assert rl.allow("ip1") is True
    assert rl.allow("ip1") is True
    assert rl.allow("ip1") is False        # third in the window is blocked


def test_window_resets():
    t = [0.0]
    rl = RateLimiter(limit=1, window_seconds=60, now=lambda: t[0])
    assert rl.allow("ip1") is True
    assert rl.allow("ip1") is False
    t[0] = 61.0                            # advance past the window
    assert rl.allow("ip1") is True


def test_keys_are_independent():
    t = [0.0]
    rl = RateLimiter(limit=1, window_seconds=60, now=lambda: t[0])
    assert rl.allow("ip1") is True
    assert rl.allow("ip2") is True         # different key, own budget
