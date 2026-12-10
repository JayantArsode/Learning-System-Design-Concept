# Load Balancing

The load balancing simply means distributing multiple client request across multiple servers while checking health of server and even adding or deleting server based on traffic or some metrics. Load Balancer is it's in kind of server (**reverse proxy** as it has bidirectional traffic) that distributes this request.

```mermaid
flowchart LR
    D[Client D] --> LB{{Load Balancer}}
    E[Client E] --> LB
    LB --> A[Server A]
    LB --> B[Server B]
    LB --> C[Server C]
    LB -. health checks .-> A
    LB -. health checks .-> B
    LB -. health checks .-> C
```

---

## Types of Load Balancer

| Type | OSI layer | Traffic | Routes on |
|---|---|---|---|
| **ALB** (Application) | 7, Application | HTTP, HTTPS, gRPC, WebSocket | path, host, headers, query string, method, source IP |
| **NLB** (Network) | 4, Transport | TCP, UDP, TLS | protocol, IP, port |
| **GWLB** (Gateway) | 3, Network | IP packets | sends traffic through appliances (GENEVE, port 6081) |

### ALB (Application Load Balancer)
Called the Application Load Balancer, it sits on the 7th layer of the OSI model (application layer). It handles HTTP, HTTPS, gRPC and WebSocket traffic, and it load balances using application-layer parameters such as path, host, headers, query string, HTTP method and source IP.

### NLB (Network Load Balancer)
Called the Network Load Balancer, it sits on the 4th layer of the OSI model (transport layer). It works with TCP, UDP and TLS traffic and load balances based on protocol, IP and port. It's built for very high performance and low latency, and it gives a static IP per AZ (an Elastic IP can be attached).

### GWLB (Gateway Load Balancer)
Called the Gateway Load Balancer, it sits on the 3rd layer of the OSI model (network layer) and works with IP packets. It sends traffic through third-party virtual appliances such as firewalls, IDS/IPS and deep packet inspection tools before the traffic reaches its destination. It uses the GENEVE protocol on port 6081.

```mermaid
flowchart LR
    Client --> GWLB --> FW[Firewall / IDS appliance] --> GWLB2[GWLB] --> App[Application]
```

---

## Some Popular Load Balancing Strategies

> **Setup:** Servers A, B, C · Clients D, E · Load Balancer LB

### 1. Static Load Balancing Strategies

#### Round Robin
Requests go to each server one by one in a fixed rotation, whichever client sends them.

```
D → LB → A
E → LB → B
D → LB → C
E → LB → A
```

#### Sticky Round Robin
The first request from a client is assigned by round robin, and every later request from that client goes to the same server for the whole session. The client is usually tracked with a cookie.

```
D → LB → A,  E → LB → B
after that:  D → always A,  E → always B
```

#### Weighted Round Robin
Round robin where each server has a weight, and a server with a higher weight gets more requests. This helps when servers have different capacities.

```
A=3, B=1, C=1  →  out of every 5 requests: A gets 3, B gets 1, C gets 1
```

#### IP/URL Hash
The LB runs a hash function on the client's IP (or the request URL) and uses the result to pick a server, e.g. `hash(IP) % 3`. Because the same input always gives the same hash, the same client or URL always lands on the same server. Servers don't have their own hash that gets "matched"; the server is calculated from the hash.

### 2. Dynamic Load Balancing Strategies

#### Least Time
Sends the request to the server with the fastest response time right now. It's often combined with the number of active connections.

#### Least Connections
Sends the request to the server with the fewest active connections at that moment.

### Strategy comparison

| Strategy | Type | Same client → same server? | Uses server state? | Good for |
|---|---|---|---|---|
| **Round Robin** | static | no | no | equal servers, short requests |
| **Weighted Round Robin** | static | no | no (only fixed weights) | servers of different sizes |
| **Sticky Round Robin** | static | yes (cookie) | no | sessions kept in server memory |
| **IP/URL Hash** | static | yes | no | caching per server, simple stickiness |
| **Consistent Hashing** | static | yes, even when servers change | no | caches / shards, scaling up and down |
| **Least Connections** | dynamic | no | active connections | long or uneven requests (WebSockets, uploads) |
| **Least Time** | dynamic | no | response time | servers with changing speed |

---

## AWS link

- **ALB** uses Round Robin by default and also supports Least Outstanding Requests (similar to Least Connections).
- **NLB** uses a flow hash on protocol, IPs and ports.
- **Sticky sessions** on ALB use cookies.

<!-- note image: add your image here, e.g. ![diagram](images/lb.png) -->

---

## From the challenge

What I built in `challenge/solution.py`, level by level.

```mermaid
flowchart TB
    subgraph L1[Level 1]
        Base[BaseLoadBalancer<br/>registry + health + connections] --> RR[RoundRobinBalancer]
    end
    subgraph L2[Level 2]
        Base --> WRR[WeightedRoundRobinBalancer]
        Base --> LC[LeastConnectionsBalancer]
    end
    subgraph L3[Level 3]
        Base --> CH[ConsistentHashBalancer]
    end
    subgraph L4[Level 4]
        HT[HealthTracker] -. mark_healthy / mark_unhealthy .-> Base
    end
```

### Request lifecycle (Level 1)

Every strategy shares the same base: a registry of backends, healthy/unhealthy flags and connection counts. A subclass only decides **which** healthy backend gets the next request (`_select`).

```mermaid
sequenceDiagram
    participant Client
    participant LB as BaseLoadBalancer
    participant S as _select (strategy)
    Client->>LB: get_backend(key)
    LB->>LB: list healthy backends (none -> NoHealthyBackendError)
    LB->>S: pick one
    S-->>LB: backend b
    LB->>LB: b.active_connections += 1
    LB-->>Client: b
    Note over Client: request runs
    Client->>LB: release(b.id)
    LB->>LB: b.active_connections -= 1
```

- Backends are kept in **insertion order** (`OrderedDict`): order is what breaks ties.
- Duplicate ids and weight <= 0 raise `ValueError`; unknown ids raise `KeyError`.
- Unhealthy backends are skipped by every strategy, but stay registered.

**Round Robin:** a counter that goes up on every request; pick `healthy[counter % len(healthy)]`.
```
healthy a, b, c:   1->a  2->b  3->c  4->a ...
b goes unhealthy:  rotation continues over a, c only
```

### Smooth Weighted Round Robin

```
Weights A=5, B=1, C=1
Bursty: A A A A A B C
Smooth: A A B A C A A
```

Plain weighted round robin sends the heavy server its whole share in a burst. The **smooth** version (the one nginx uses) spreads it out.

**How it works**, every request:
1. Every healthy backend's score goes up by its weight.
2. The highest score wins (tie: earliest added).
3. The winner's score goes down by the **total** weight.

Trace for A=5, B=1, C=1 (total 7):

| Request | Scores after step 1 (A, B, C) | Winner | Scores after step 3 |
|---|---|---|---|
| 1 | 5, 1, 1 | **A** | -2, 1, 1 |
| 2 | 3, 2, 2 | **A** | -4, 2, 2 |
| 3 | 1, 3, 3 | **B** | 1, -4, 3 |
| 4 | 6, -3, 4 | **A** | -1, -3, 4 |
| 5 | 4, -2, 5 | **C** | 4, -2, -2 |
| 6 | 9, -1, -1 | **A** | 2, -1, -1 |
| 7 | 7, 0, 0 | **A** | 0, 0, 0 |

- After one full cycle (sum of weights = 7 requests) every score is back to 0, so the split is **exact** per cycle: A 5, B 1, C 1.
- Only the **ratio** of weights matters: 10/2/2 gives the same order as 5/1/1.
- One loop over the backends per request: O(n).

### Least Connections

Pick the healthy backend with the fewest `active_connections`; ties go to the earliest added.

```
a=2, b=0, c=1  -> b
a=0, b=0, c=0  -> a  (tie, earliest)
```

- It only works if callers `release()` when a request finishes, otherwise counts only grow.
- Better than round robin when requests have very different lengths: a server stuck with slow requests stops getting new ones.

### Consistent Hashing

```mermaid
flowchart LR
    k1([key: alice]) -.->|walk clockwise| B
    subgraph Ring
        direction LR
        A((A)) --> B((B)) --> C((C)) --> A2((A)) --> B2((B)) --> C2((C)) --> A
    end
```

| | `hash % N` | Consistent hashing |
|---|---|---|
| Same key → same server | ✅ | ✅ |
| Add/remove a server | almost all keys move | only ~1/N of keys move |
| Fair spread | ✅ | ✅ (with virtual nodes) |

**Why not `hash % N`?** Going from 3 to 4 servers changes `N`, so almost every key maps somewhere new. For caches that means almost every lookup suddenly misses.

**How the ring works:**
1. Hash positions go from 0 to 2³² around a circle (md5 of the string, cut down).
2. Each backend is placed at **100 virtual nodes**: `hash("a-0")`, `hash("a-1")`, ... `hash("a-99")`.
3. A key goes to the **first virtual node clockwise** from `hash(key)`, found by binary search on the sorted positions. Past the end, wrap to the start.
4. If that owner is unhealthy, keep walking clockwise to the next healthy one.

```
positions:  ... 120(b)  480(a)  910(c)  1300(a) ...
hash("alice") = 500  ->  first position > 500 is 910  ->  c
```

- **Virtual nodes** fix uneven spread: with 1 point per server, one server can own a huge arc; with 100 the arcs average out.
- **Adding** a server: it takes keys only from the arcs just before its points. **Removing** one: only its keys move to the next owners clockwise. Everything else stays put.
- Unhealthy is different from removed: the points stay, keys walk past them, and come back when it's healthy again.
- Lookup cost: O(log(n × replicas)) for the binary search.

### Health Checks / Circuit Breaker

```mermaid
stateDiagram-v2
    [*] --> NORMAL
    NORMAL --> TRIPPED: N failures in a row
    TRIPPED --> PROBATION: timeout passed (refresh)
    PROBATION --> NORMAL: 1 success
    PROBATION --> TRIPPED: 1 failure
```

**Active vs passive health checks:**

| | Active | Passive (what `HealthTracker` does) |
|---|---|---|
| How | LB pings `/health` every few seconds | watch real request results |
| Finds dead servers | even with no traffic | only when traffic hits them |
| Extra load | constant pings | none |

**Rules in my `HealthTracker`** (default `failure_threshold=3`, `recovery_timeout=30s`):

| State | Event | Result |
|---|---|---|
| NORMAL | success | failure streak reset to 0 |
| NORMAL | failure | streak +1; at 3 in a row → TRIPPED (marked unhealthy, time saved) |
| TRIPPED | `refresh()` before 30s | stays out |
| TRIPPED | `refresh()` at ≥ 30s | marked healthy, enters PROBATION |
| PROBATION | success | back to NORMAL |
| PROBATION | failure | straight back to TRIPPED (no 3-strike grace) |

```
t=0   fail, fail, fail      -> a TRIPPED at t=0
t=29  refresh()             -> 29s passed, a stays out
t=30  refresh()             -> a on PROBATION, gets traffic again
t=31  fail                  -> TRIPPED again, timer restarts at 31
```

- A **success in between resets** the streak: fail, fail, success, fail is not 3 in a row.
- Time comes from an injected `clock`, so tests can move time without sleeping.
- Same idea as a **circuit breaker** in microservices: CLOSED (normal), OPEN (tripped), HALF-OPEN (probation).

### Thread Safety (Lock vs RLock)

| | `Lock` | `RLock` |
|---|---|---|
| Same thread takes it twice | ❌ deadlock | ✅ allowed |
| Other threads | wait | wait |

- One `RLock` per balancer guards the registry and every subclass's extra state (rotation counter, scores, ring).
- `RLock` because locked methods call other locked methods: `get_backend` → `healthy_backends`, and subclass `add_backend` → `super().add_backend()`.
- Registry and ring change **as one unit** under the lock, so a lookup never sees a half-built ring.
- Level 5 check: 8 threads × 500 requests on 4 backends → exactly 1000 each, and connection counts add up to 4000.
- The GIL hides most races, so passing tests don't prove safety. The point is to reason about every read-modify-write (`counter += 1`, `active_connections += 1`).

---

## Quick interview checklist

- [ ] L4 or L7? (do I need to route on path/headers, or just pass TCP through?)
- [ ] Which strategy, and why? (equal servers → RR; different sizes → weighted; long requests → least connections; caches/sharding → consistent hashing)
- [ ] Sessions: sticky, or stateless servers with shared session store?
- [ ] Health checks: active, passive, or both; thresholds and recovery time.
- [ ] The LB itself is a single point of failure: run two (active/passive or DNS across several).
- [ ] TLS termination at the LB?
- [ ] Scaling: add/remove servers without dropping in-flight requests (connection draining).
