# Caching

The major problem with querying databases again and again is that it take some bandwidth. Not only in case of databases but also cdn, load balancers, api gateways and certain servers may need frequently used data and querying it from somewhere takes data time and resources. Here is where cache helpful rather that reading data from disk we read it from faster memory like RAM.

```mermaid
flowchart LR
    App[Application] -->|1. read| Cache[(Cache in RAM)]
    Cache -->|cache hit| App
    App -->|2. cache miss| DB[(Database on disk)]
    DB -->|3. store copy| Cache
```

| Term | Meaning |
|---|---|
| **Cache hit** | data found in the cache, fast path |
| **Cache miss** | not in the cache, go to the slow source |
| **Hit rate** | hits / (hits + misses); the number that says if a cache is worth it |
| **Eviction** | throwing a key out because the cache is full |
| **TTL** | time to live; after it, the cached copy stops counting |
| **Stale data** | cached copy that no longer matches the source |

---

## Cache levels

RAM majorly has three type of cache L1 Cache(Fastest But Smallest),L2 Cache(Fast and have more space),L3(Slow and Has More Storage).

| Level | Speed | Size |
|---|---|---|
| **L1** | Fastest | Smallest |
| **L2** | Fast | More space |
| **L3** | Slow | More storage |

> L1/L2/L3 are actually CPU caches that sit in front of RAM. The same idea repeats at every layer of a system: a smaller, faster store in front of a bigger, slower one.

```
CPU L1/L2/L3  ->  RAM  ->  SSD/disk  ->  network
  (ns)            (~100 ns)  (~100 µs)     (ms)
```

This are used to store frequently accessed data and store data in cache that can be access if we have **cache hit**.

### Where caches live in a system

```mermaid
flowchart LR
    U[User] --> B[Browser cache]
    B --> CDN[CDN edge cache]
    CDN --> LB[Load balancer / API gateway]
    LB --> S[App server<br/>in-process cache]
    S --> R[(Shared cache<br/>Redis / Memcached)]
    R --> DB[(Database<br/>+ its own buffer cache)]
```

| Layer | Caches | Example |
|---|---|---|
| Browser | static files, API responses | `Cache-Control: max-age=3600` |
| CDN | images, JS, video, pages near the user | edge server in the user's city |
| App server (in-process) | hot objects in local memory | an `LRUCache` like Level 1; fastest but not shared |
| Shared cache | sessions, profiles, query results | Redis / Memcached cluster |
| Database | recently read pages | buffer pool |

---

## Some Cache Library Or Tools

### Memcached
This is simple **key value store** that act as cache and store data temporarily for short period of time. Facebook do use optimized version of this.

### Redis
This is more new and advance type caching system as it also support cache save or **retention** for good amount of time. This also support data structures like **set, sorted set and hash**. It also support **pub sub** kind of thing.

| | Memcached | Redis |
|---|---|---|
| Data | key value | key value, set, sorted set, hash |
| Retention | temporary, short period | can save / retain for long |
| Extras | multi-threaded, very simple | pub sub, replication |
| Eviction | LRU | LRU, LFU, TTL-based (configurable) |

### Distributed cache
As we learnt in load balancer about **ConsistentHashCaching** same concept can be used here to have multiple **cache shards** accors multiple cluster in a distributed system.

```mermaid
flowchart LR
    App[Application] --> Ring{{Consistent hash ring}}
    Ring -->|keys A-F| S1[(Cache shard 1)]
    Ring -->|keys G-P| S2[(Cache shard 2)]
    Ring -->|keys Q-Z| S3[(Cache shard 3)]
```

With consistent hashing, adding or removing a shard only moves the keys of that one shard; the others keep their hit rate.

---

## From the challenge

### Eviction policies

A cache is always smaller than the data behind it, so when it is full one key has to go. The policy decides which.

| Policy | Evicts | Good at | Weak at |
|---|---|---|---|
| **LRU** | least recently used key | recent data gets reused | one big scan flushes everything |
| **LFU** | least often used key (tie: least recent) | long-term popular keys | old favourites stick around |
| **TTL** | anything past its expiry time | bounding staleness | not a policy for a full cache on its own |

**LRU** (Level 1), capacity 3:
```
put a, b, c     order: [a, b, c]      (oldest use first)
get a           order: [b, c, a]
put d           full -> evict b       order: [c, a, d]
```
- Built on an `OrderedDict`: move a key to the end on every use, pop from the front to evict. Every operation O(1).
- `in`, `len()` and `keys()` are peeks and must not count as a use.
- Updating an existing key never evicts.

**LFU** (Level 3), capacity 2:
```
put a, put b, get a, get a      freq a=3, b=1
put c                           evict b (lowest frequency, not oldest)
```
- Ties at the same frequency go to the key used longest ago. Frequency says *how many* times, not *when*.
- A key that is deleted and comes back starts again at 1.
- Implementation: one heap of `(frequency, use counter, key)` that lives as long as the cache.
  - Every use pushes a new entry; old entries stay in the heap.
  - On eviction, pop and **skip stale entries** (the entry's counter isn't the key's latest one).
  - O(log n) per operation. Rebuilding or sorting on each eviction is O(n) and too slow for 10 000 keys.

**LRU vs LFU in one line:** LRU forgets quickly (good for changing traffic), LFU remembers popularity (good for stable hot keys, but slow to forget yesterday's hits).

### TTL entry lifecycle

```mermaid
stateDiagram-v2
    [*] --> LIVE: put
    LIVE --> LIVE: put again (TTL restarts)
    LIVE --> EXPIRED: now >= put_time + ttl
    LIVE --> GONE: delete / evicted
    EXPIRED --> GONE: cache notices it
    GONE --> [*]
```

- The exact boundary is already expired: put at t=0 with ttl 10 is gone at t=10.
- An expired entry behaves exactly like a missing one: `get` misses, `in` is False, not in `len()` / `keys()`.
- **Lazy expiry:** expired entries can sit in memory until something touches them; then drop and count them **once**. Counting without dropping counts the same entry again next time.
- When full, drop expired entries first; only evict a live LRU key if that freed nothing.
- Redis does the same: expire on access, plus a small background sweep.

```
t=0  put a ttl=5
t=6  get a   -> expired: drop it, misses=1, expirations=1
t=7  get a   -> just missing:     misses=2, expirations=1
```

### Read / write strategies

| Strategy | Write goes to | DB writes | Risk |
|---|---|---|---|
| **Cache-aside** | DB, then delete cache entry | 1 per write | first read after write is a miss |
| **Write-through** | DB and cache together | 1 per write | slower writes |
| **Write-back** | cache only, DB later | on flush / eviction | data loss if cache dies |

**Cache-aside** (lazy loading, the most common):
```mermaid
sequenceDiagram
    participant App
    participant Cache
    participant DB
    App->>Cache: get(k)
    Cache-->>App: miss
    App->>DB: get(k)
    DB-->>App: value
    App->>Cache: put(k, value)
    Note over App,DB: write(k, v2)
    App->>DB: put(k, v2)
    App->>Cache: delete(k)
```
- Delete on write instead of updating: two writers updating the cache in the wrong order could leave a stale value forever; a delete just causes one extra miss.
- A key the DB doesn't have (`None`) is **not** cached, so a later DB write is seen right away.

**Write-through:** write the DB **first**, then the cache. If the DB write fails the cache still holds the old (correct) value.

**Write-back** (write-behind):
```mermaid
stateDiagram-v2
    [*] --> CLEAN: read miss (load from DB)
    [*] --> DIRTY: write
    CLEAN --> DIRTY: write
    DIRTY --> CLEAN: flush (DB write)
    CLEAN --> [*]: evicted (no DB write)
    DIRTY --> [*]: evicted (DB write first)
```
- Many writes to one key before `flush()` cost one DB write.
- The cache's `on_evict` hook is what makes it safe: a dirty key is saved before it is dropped.
- That's why `WriteBack` creates its own cache: it needs to wire the eviction hook.
- Anything dirty is lost if the cache process crashes before a flush.

### Thread safety

- Every method that reads several things or changes anything holds the lock for its **whole** body, including `super()` calls.
- **`Lock` vs `RLock`:** an `RLock` lets the same thread take it again. Needed when a locked method calls another locked method (`TTLCache.put` → `_drop_expired_ttl_keys`, or `on_evict` calling back in). A plain `Lock` would deadlock.

```
Lock:   with lock: with lock:   -> same thread waits for itself forever
RLock:  with lock: with lock:   -> allowed, released after both exits
```

### Cache stampede

```
t=0.00  key "home" expires
t=0.01  10 000 requests miss  -->  without protection: 10 000 DB calls
                              -->  with protection:    1 DB call, rest wait
```

Also called **thundering herd**. Fix used in Level 5 (**single-flight** / request coalescing):

```mermaid
sequenceDiagram
    participant T1 as Thread 1 (leader)
    participant T2 as Threads 2..N
    participant DB
    T1->>T1: miss, no load in flight -> register one
    T2->>T2: miss, load in flight -> wait
    T1->>DB: get("home")
    DB-->>T1: "<html>"
    T1->>T1: cache it, remove from in-flight, wake waiters
    T2-->>T2: return the same "<html>"
```

- Only the in-flight table is locked; the DB call happens outside the lock, so different keys load in parallel.
- If the load fails, every waiter gets the error, nothing is cached, and the next read retries.
- Other fixes in real systems: TTL **jitter** (keys don't all expire together), **refresh-ahead** (reload a hot key just before it expires), serving the stale value while one request refreshes it.

---

## Quick interview checklist

- [ ] What to cache, and what hit rate makes it worth it?
- [ ] Where: browser, CDN, in-process, shared (Redis), or several layers?
- [ ] Eviction policy: LRU, LFU, TTL?
- [ ] How stale may data be? TTL vs invalidate on write.
- [ ] Write strategy: cache-aside, write-through, write-back?
- [ ] How to shard: consistent hashing.
- [ ] Failure modes: stampede, hot key, cache down (does the DB survive the full load?).
