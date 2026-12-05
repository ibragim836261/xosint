from app.cache import CACHE_TTL_SECONDS, cache_results, read_cached_results, search_cache_key


class FakeRedis:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key)

    def setex(self, key, ttl, value):
        self.values[key] = value.encode("utf-8")
        self.ttl = ttl


def test_cache_is_user_scoped_and_skips_sensitive_targets():
    alice_key = search_cache_key(None, "alice-user-id", "username", "ExampleUser")
    assert alice_key == search_cache_key(None, "alice-user-id", "username", "exampleuser")
    assert alice_key != search_cache_key(None, "bob-user-id", "username", "exampleuser")
    assert search_cache_key(None, "alice-user-id", "username", "person@example.org") is None
    assert search_cache_key(None, "alice-user-id", "image_reverse", "https://example.org/photo.jpg") is None


def test_cache_round_trip_and_partial_results_are_not_stored():
    redis = FakeRedis()
    results = [{"source": "DNS", "confidence": 0.98}]
    assert cache_results(redis, "key", results)
    assert redis.ttl == CACHE_TTL_SECONDS == 900
    assert read_cached_results(redis, "key") == results
    assert not cache_results(redis, "partial", [{"kind": "module_status", "status": "limited"}])
    assert read_cached_results(redis, "partial") is None
