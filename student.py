"""CSAI 302 Lab 11 Practice — standard-library implementation."""
import bisect
import math
import threading
import time
from collections import OrderedDict, defaultdict

MISSING = object()
_INVALIDATE = object()


class SharedStore:
    """Thread-safe shared L2 cache with TTL, LRU, and pub/sub."""
    def __init__(self, clock=time.monotonic, max_keys=None):
        self.clock = clock
        self.max_keys = max_keys
        self._data = OrderedDict()
        self._subscribers = []
        self._versions = defaultdict(int)
        self._lock = threading.RLock()

    def _purge_expired(self):
        now = self.clock()
        expired = [k for k, (_, deadline) in self._data.items()
                   if deadline is not None and deadline <= now]
        for key in expired:
            self._data.pop(key, None)

    def get(self, key):
        with self._lock:
            entry = self._data.get(key, MISSING)
            if entry is MISSING:
                return MISSING
            value, deadline = entry
            if deadline is not None and deadline <= self.clock():
                del self._data[key]
                return MISSING
            self._data.move_to_end(key)
            return value

    def set(self, key, value, ttl=None):
        with self._lock:
            self._purge_expired()
            deadline = None if ttl is None else self.clock() + max(0.0, ttl)
            self._data[key] = (value, deadline)
            self._data.move_to_end(key)
            if self.max_keys is not None:
                while len(self._data) > max(0, self.max_keys):
                    self._data.popitem(last=False)

    def delete(self, key):
        with self._lock:
            entry = self._data.get(key, MISSING)
            if entry is MISSING:
                return False
            if entry[1] is not None and entry[1] <= self.clock():
                del self._data[key]
                return False
            del self._data[key]
            return True

    def subscribe(self, callback):
        with self._lock:
            self._subscribers.append(callback)

    def publish(self, message):
        with self._lock:
            callbacks = tuple(self._subscribers)
        for callback in callbacks:
            callback(message)

    def _version(self, key):
        with self._lock:
            return self._versions[key]

    def _invalidate(self, key):
        """Atomically advance generation and remove L2 before notifying peers."""
        with self._lock:
            self._versions[key] += 1
            self._data.pop(key, None)
            version = self._versions[key]
            callbacks = tuple(self._subscribers)
        message = (_INVALIDATE, key, version)
        for callback in callbacks:
            callback(message)
        return version

    def _set_if_version(self, key, value, ttl, version):
        with self._lock:
            if self._versions[key] != version:
                return False
            self._purge_expired()
            deadline = None if ttl is None else self.clock() + max(0.0, ttl)
            self._data[key] = (value, deadline)
            self._data.move_to_end(key)
            if self.max_keys is not None:
                while len(self._data) > max(0, self.max_keys):
                    self._data.popitem(last=False)
            return True


class TieredCache:
    """Per-server L1 in front of a shared SharedStore L2."""
    def __init__(self, loader, store, clock=time.monotonic, l1_size=128,
                 l1_ttl=5.0, l2_ttl=60.0, negative_ttl=10.0):
        self.loader, self.store, self.clock = loader, store, clock
        self.l1_size, self.l1_ttl = max(0, l1_size), max(0.0, l1_ttl)
        self.l2_ttl, self.negative_ttl = max(0.0, l2_ttl), max(0.0, negative_ttl)
        self.stats = {"l1_hits": 0, "l2_hits": 0, "loads": 0, "negative_hits": 0}
        self.last_tier = None
        self._l1 = OrderedDict()
        self._lock = threading.RLock()
        self._flights = {}
        store.subscribe(self._on_message)

    def _on_message(self, message):
        if isinstance(message, tuple) and len(message) == 3 and message[0] is _INVALIDATE:
            with self._lock:
                self._l1.pop(message[1], None)

    def _l1_get(self, key):
        with self._lock:
            entry = self._l1.get(key, MISSING)
            if entry is MISSING:
                return MISSING
            value, deadline, version = entry
            if deadline <= self.clock() or version != self.store._version(key):
                self._l1.pop(key, None)
                return MISSING
            self._l1.move_to_end(key)
            return value

    def _l1_set(self, key, value, version, ttl):
        if self.l1_size <= 0 or ttl <= 0:
            return
        with self._lock:
            if version != self.store._version(key):
                return
            self._l1[key] = (value, self.clock() + min(self.l1_ttl, ttl), version)
            self._l1.move_to_end(key)
            while len(self._l1) > self.l1_size:
                self._l1.popitem(last=False)

    def _cache_value(self, key, value, version):
        ttl = self.negative_ttl if value is None else self.l2_ttl
        if self.store._set_if_version(key, value, ttl, version):
            self._l1_set(key, value, version, ttl)

    def get(self, key):
        value = self._l1_get(key)
        if value is not MISSING:
            self.last_tier = "L1"
            self.stats["l1_hits"] += 1
            if value is None:
                self.stats["negative_hits"] += 1
            return value

        value = self.store.get(key)
        if value is not MISSING:
            self.last_tier = "L2"
            self.stats["l2_hits"] += 1
            if value is None:
                self.stats["negative_hits"] += 1
            version = self.store._version(key)
            ttl = self.negative_ttl if value is None else self.l2_ttl
            self._l1_set(key, value, version, ttl)
            return value

        # Per-key single-flight: unrelated keys use independent Events.
        version = self.store._version(key)
        flight_key = (key, version)
        with self._lock:
            flight = self._flights.get(flight_key)
            leader = flight is None
            if leader:
                flight = {"event": threading.Event(), "value": MISSING, "error": None}
                self._flights[flight_key] = flight
        if not leader:
            flight["event"].wait()
            if flight["error"] is not None:
                raise flight["error"]
            return flight["value"]

        try:
            self.stats["loads"] += 1
            value = self.loader(key)
            flight["value"] = value
            self.last_tier = "loader"
            self._cache_value(key, value, version)
            return value
        except BaseException as exc:
            flight["error"] = exc
            raise
        finally:
            with self._lock:
                self._flights.pop(flight_key, None)
                flight["event"].set()

    def put(self, key, value):
        version = self.store._invalidate(key)
        self._cache_value(key, value, version)

    def invalidate(self, key):
        self.store._invalidate(key)


class LearnedIndex:
    """Piecewise-linear rank model with an eps-bounded prediction guarantee."""
    def __init__(self, keys, eps=32, buffer_limit=256):
        self.eps = max(0, int(eps))
        self.buffer_limit = max(1, int(buffer_limit))
        self.keys = sorted(set(keys))
        self.buffer = []
        self.segments = []
        self.last_probes = 0
        self.retrains = 0
        self._build_segments()

    def _build_segments(self):
        self.segments = []
        n = len(self.keys)
        if not n:
            return
        start = 0
        while start < n:
            x0 = self.keys[start]
            low, high = -float("inf"), float("inf")
            end = start + 1
            while end < n:
                dx = self.keys[end] - x0
                dy = end - start
                lo = (dy - self.eps) / dx
                hi = (dy + self.eps) / dx
                new_low, new_high = max(low, lo), min(high, hi)
                if new_low > new_high:
                    break
                low, high = new_low, new_high
                end += 1
            if end == start + 1:
                slope = 0.0
            else:
                slope = (low + high) / 2.0
            self.segments.append((x0, start, slope))
            if end >= n:
                break
            start = max(start + 1, end - 1)

    def _segment(self, key):
        if not self.segments:
            return None
        starts = [seg[0] for seg in self.segments]
        i = bisect.bisect_right(starts, key) - 1
        return self.segments[max(0, i)]

    def predict(self, key):
        seg = self._segment(key)
        if seg is None:
            return 0
        x0, y0, slope = seg
        return int(round(y0 + (key - x0) * slope))

    def lookup(self, key):
        self.last_probes = 0
        if not self.keys:
            return None
        pred = self.predict(key)
        lo = max(0, pred - self.eps)
        hi = min(len(self.keys), pred + self.eps + 1)
        left = bisect.bisect_left(self.keys, key, lo, hi)
        # Count the binary-search comparisons, including the final equality check.
        width = hi - lo
        self.last_probes = (math.ceil(math.log2(width + 1)) if width else 0) + (1 if width else 0)
        if left < hi and self.keys[left] == key:
            return left
        return None

    def contains(self, key):
        i = bisect.bisect_left(self.keys, key)
        if i < len(self.keys) and self.keys[i] == key:
            return True
        j = bisect.bisect_left(self.buffer, key)
        return j < len(self.buffer) and self.buffer[j] == key

    def insert(self, key):
        i = bisect.bisect_left(self.keys, key)
        if i < len(self.keys) and self.keys[i] == key:
            return
        j = bisect.bisect_left(self.buffer, key)
        if j < len(self.buffer) and self.buffer[j] == key:
            return
        self.buffer.insert(j, key)
        if len(self.buffer) >= self.buffer_limit:
            self.keys = sorted(self.keys + self.buffer)
            self.buffer = []
            self.retrains += 1
            self._build_segments()

    def range(self, lo, hi):
        a = self.keys[bisect.bisect_left(self.keys, lo):bisect.bisect_left(self.keys, hi)]
        b = self.buffer[bisect.bisect_left(self.buffer, lo):bisect.bisect_left(self.buffer, hi)]
        return list(heap_merge(a, b))

    def __len__(self):
        return len(self.keys) + len(self.buffer)


def heap_merge(a, b):
    """Merge two sorted lists without requiring another dependency."""
    i = j = 0
    while i < len(a) and j < len(b):
        if a[i] <= b[j]:
            yield a[i]; i += 1
        else:
            yield b[j]; j += 1
    yield from a[i:]
    yield from b[j:]


def item_similarity(interactions, a, b):
    buyers = defaultdict(set)
    for user, item in interactions:
        buyers[item].add(user)
    A, B = buyers[a], buyers[b]
    if not A or not B:
        return 0.0
    return len(A & B) / math.sqrt(len(A) * len(B))


def recommend(interactions, user, n=5):
    if n <= 0:
        return []
    buyers = defaultdict(set)
    for u, item in interactions:
        buyers[item].add(u)
    purchased = {item for u, item in interactions if u == user}
    scores = {}
    for candidate in buyers:
        if candidate in purchased:
            continue
        score = sum(len(buyers[item] & buyers[candidate]) /
                    math.sqrt(len(buyers[item]) * len(buyers[candidate]))
                    for item in purchased if buyers[item] and buyers[candidate])
        if score > 0:
            scores[candidate] = score
    ranked = sorted(scores, key=lambda item: (-scores[item], str(item)))
    if len(ranked) < n:
        popular = sorted((item for item in buyers if item not in purchased and item not in scores),
                         key=lambda item: (-len(buyers[item]), str(item)))
        ranked.extend(popular[:n-len(ranked)])
    return ranked[:n]
