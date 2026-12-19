"""Original edge-case tests for CSAI 302 Lab 11."""
import threading
import unittest
from student import SharedStore, TieredCache, LearnedIndex, MISSING


class ExtraTests(unittest.TestCase):
    def test_shared_store_lru_eviction_order(self):
        store = SharedStore(max_keys=2)
        store.set("a", 1); store.set("b", 2)
        store.get("a")
        store.set("c", 3)
        self.assertEqual(store.get("a"), 1)
        self.assertIs(store.get("b"), MISSING)
        self.assertEqual(store.get("c"), 3)

    def test_loader_error_then_success(self):
        calls = [0]
        def loader(key):
            calls[0] += 1
            if calls[0] == 1:
                raise RuntimeError("temporary")
            return "recovered"
        cache = TieredCache(loader, SharedStore())
        with self.assertRaises(RuntimeError):
            cache.get("x")
        self.assertEqual(cache.get("x"), "recovered")
        self.assertEqual(calls[0], 2)

    def test_cross_instance_stale_fill_is_not_cached(self):
        started, release = threading.Event(), threading.Event()
        data = {"x": "old"}
        def loader(key):
            value = data[key]
            started.set()
            release.wait(2)
            return value
        store = SharedStore()
        reader_cache = TieredCache(loader, store)
        writer_cache = TieredCache(lambda key: data.get(key), store)
        result = []
        thread = threading.Thread(target=lambda: result.append(reader_cache.get("x")))
        thread.start()
        self.assertTrue(started.wait(1))
        data["x"] = "new"
        writer_cache.invalidate("x")
        release.set()
        thread.join()
        self.assertEqual(result, ["old"])
        self.assertIs(store.get("x"), MISSING)
        self.assertEqual(reader_cache.get("x"), "new")

    def test_learned_index_empty_and_duplicates(self):
        index = LearnedIndex([], eps=2, buffer_limit=3)
        index.insert(4); index.insert(4); index.insert(1)
        self.assertEqual(len(index), 2)
        self.assertTrue(index.contains(4))
        self.assertEqual(index.range(0, 5), [1, 4])
        self.assertIsNone(index.lookup(4))

    def test_put_on_one_server_visible_to_another(self):
        store = SharedStore()
        a = TieredCache(lambda k: "db", store)
        b = TieredCache(lambda k: "db", store)
        a.put("product", {"price": 25})
        self.assertEqual(b.get("product"), {"price": 25})
        self.assertEqual(b.last_tier, "L2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
