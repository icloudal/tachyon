from accounts import throttle


def test_acquire_counts_before_check():
    allowed = [throttle.acquire("anna", "10.0.0.1") for _ in range(throttle.MAX_PER_USER + 3)]
    assert allowed.count(True) == throttle.MAX_PER_USER and allowed[-1] is False


def test_success_does_not_fill_ip_counter():
    for i in range(throttle.MAX_PER_IP + 5):
        assert throttle.acquire(f"user{i}", "10.0.0.2")
        throttle.succeeded(f"user{i}", "10.0.0.2")
