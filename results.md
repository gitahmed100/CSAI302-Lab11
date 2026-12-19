# CSAI 302 — Lab 11 Practice Results

## Implementation and representation choices

- **SharedStore:** an `OrderedDict` stores `(value, expiry_time)` entries. A re-entrant lock protects the data, subscriber list, and per-key generation counters. Expired entries are purged before capacity-based insertion; moving a key to the end records an LRU use.
- **TieredCache:** each server has its own bounded `OrderedDict` for L1. `None` is a valid cached negative result, while `MISSING` means no cache entry. Per-key, per-generation events implement single-flight loading. Shared generation counters make invalidation visible to all cache instances and prevent a load from an older generation from filling either tier.
- **LearnedIndex:** trained keys are kept sorted. Each segment is `(first_key, first_position, slope)`. The slope is selected from the intersection of the error constraints for all keys in that segment. Segments overlap at a boundary key so every trained key remains covered. Insertions are kept in a sorted buffer and trigger a merge/retrain at `buffer_limit`.
- **Recommender:** buyer sets are deduplicated with Python sets. Candidate scores are summed item cosine similarities; deterministic name ordering breaks ties.

## Required cases

| Case | Observed outcome |
|---|---|
| 1. Cold lookup, then second server | First server misses L1 and L2, calls the loader once, and fills both tiers. The second server misses its own L1 but reads L2, copies the result into its L1, and does not call the loader. |
| 2. 32 simultaneous readers; loader takes 0.2 s | With single flight, one loader call serves all 32 callers. Without single flight, all 32 callers can independently call the loader. If the loader raises, all callers waiting on that flight receive the exception; the failed result is not cached and a later call retries. |
| 3. Stale-fill race | Reader A starts loading generation 0. Server B invalidates the key, advancing the shared generation and deleting L2/L1 entries. A's caller still receives the value it read, but its generation-0 result cannot be cached. The next read starts a generation-1 load. Without the generation check, A could repopulate the cache with the old value after invalidation. |
| 4. Missing product read 1,000 times | With negative caching and no invalidation/expiry, the loader is called once; the remaining reads hit a cached `None`. Without negative caching, the loader is called 1,000 times. If the product is created during `negative_ttl`, the old negative result remains visible until expiry or explicit invalidation. |
| 5. Learned index workloads | The benchmark below reports segment counts, average final-search probes, and `log2(n)` for sequential, uniform, and lognormal key distributions at `eps=8` and `eps=64`. Sequential data uses one segment; larger `eps` generally permits fewer segments. |

## Benchmark output

The benchmark was run with the included `benchmark.py`. Counts are deterministic for its seeded workloads; elapsed times are machine-dependent.

### Cache — 40,000 requests on four servers

| L1 capacity | L1 hits | L2 hits | Loader calls | Negative hits | Stale reads |
|---|---:|---:|---:|---:|---:|
| off | 0.0% | 71.7% | 11,218 | 74 | 0 |
| 50 entries | 27.5% | 44.2% | 11,217 | 74 | 0 |
| 500 entries | 30.9% | 40.8% | 11,214 | 74 | 0 |

**Comment:** Increasing L1 capacity shifts successful reads from L2 to L1. The seeded write/invalidation workload produced zero stale reads. Loader-call counts remained nearly the same across the tested L1 capacities.

### Single flight

| Case | Loader calls | Wall time |
|---|---:|---:|
| 32 threads, one cold key, 0.2 s loader | 1 | 218 ms |

**Comment:** All 32 callers shared one in-progress load. The wall time is close to the loader delay plus thread scheduling overhead.

### Learned index

| Keys | eps | Segments | B+tree leaves (64 keys/leaf) | Average probes | log2(n) | Build |
|---|---:|---:|---:|---:|---:|---:|
| sequential | 8 | 1 | 3,125 | 6.0 | 17.6 | 0.18 s |
| sequential | 64 | 1 | 3,125 | 9.0 | 17.6 | 0.12 s |
| uniform | 8 | 1,049 | 3,125 | 6.0 | 17.6 | 0.29 s |
| uniform | 64 | 16 | 3,125 | 9.0 | 17.6 | 0.27 s |
| lognormal | 8 | 1,062 | 3,125 | 6.0 | 17.6 | 0.25 s |
| lognormal | 64 | 59 | 3,125 | 9.0 | 17.6 | 0.26 s |
| uniform + 5,000 inserts | 32 | 19 | — | — | — | 5 retrains |

**Comment:** The index uses substantially fewer model segments than the comparison B+tree leaf count, especially at `eps=64`. Sequential integer keys are represented by exactly one segment. The final search is restricted to the prediction window, so its probe count is much lower than a full binary search over 200,000 keys. A larger error tolerance reduces segment count but widens the local search window.

## Part C questions

### 1. Similarity of laptop and mouse

The buyers of `laptop` are `{u1, u2, u3}` and the buyers of `mouse` are `{u1, u2, u6}`. Their intersection is `{u1, u2}`, so the cosine similarity is `2 / sqrt(3 × 3) = 2/3 ≈ 0.6667`. The implementation returns `2/3`, matching the hand calculation and the public test.

### 2. When can recommending an already-bought item be useful?

A grocery or household-consumables shop may reasonably recommend products the customer has bought before, because customers need to replenish items such as coffee, detergent, or diapers. For that shop, I would remove the purchased-item exclusion or apply a time-based rule that allows an item to reappear after its expected replenishment period.

### 3. New users and new items

A brand-new user has no purchase history, so every collaborative score is zero and the recommender fills the list with the most popular items. A brand-new item that nobody has bought cannot be recommended by this interaction-only method because it does not appear in the interaction data and has no buyer set or similarity score. A content-based feature model or an editorial/new-arrivals list could address that cold-start problem.

### 4. Caching recommendations

I would cache each user's recommendation list in the L1/L2 cache using a key such as `recommendations:<user_id>:<catalogue_version>`. The list should be invalidated when that user makes a purchase or their relevant profile changes, and when catalogue availability or interaction data changes enough to alter recommendations. A short TTL can additionally limit how long a stale list survives if an invalidation event is missed.

### 5. Popularity fallback problem

Showing everyone the same popular products creates **popularity bias** (and reduces recommendation diversity). One way to reduce it is to diversify the final list by penalizing items already similar to selected recommendations or reserving some positions for less-popular but relevant items.

## Cache invariants, comparison, and limitations

- A load can populate the cache only if its captured per-key generation is still current. An invalidation or `put` advances that generation, so an older in-flight load cannot restore stale data.
- Positive L2 entries live for at most `l2_ttl`; negative entries live for at most `negative_ttl`. L1 entries expire no later than the smaller of their configured `l1_ttl` and the corresponding L2/negative TTL.
- L1 is bounded by `l1_size`; L2 is optionally bounded by `max_keys` and evicts the least recently used live entry.
- Compared with a B+tree having 64 keys per leaf, the learned index stores linear-model segments rather than one leaf per fixed block. The benchmark shows one segment for sequential data and fewer segments than the 3,125-leaf reference for the tested distributions. The trade-off is that a larger `eps` widens the local search interval.
- This is an in-memory teaching implementation. The shared store is shared by cache instances in the same Python process; it is not a networked Redis server and does not persist across restarts. The recommender is interaction-only and does not model item content, freshness, inventory, or user context.
- Test evidence: `test_student.py` passes all 19 supplied public tests; `test_extra.py` passes the five additional tests covering LRU eviction, retry after loader failure, cross-instance stale-fill prevention, a learned-index edge case, and cross-server write-through.