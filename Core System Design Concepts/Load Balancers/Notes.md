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

---

## AWS link

- **ALB** uses Round Robin by default and also supports Least Outstanding Requests (similar to Least Connections).
- **NLB** uses a flow hash on protocol, IPs and ports.
- **Sticky sessions** on ALB use cookies.

<!-- note image: add your image here, e.g. ![diagram](images/lb.png) -->

---

## From the challenge

> Concepts covered in `challenge/challenge.py` that aren't in the notes above. Add your own explanation under each heading.

### Smooth Weighted Round Robin

```
Weights A=5, B=1, C=1
Bursty: A A A A A B C
Smooth: A A B A C A A
```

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

### Health Checks / Circuit Breaker

```mermaid
stateDiagram-v2
    [*] --> NORMAL
    NORMAL --> TRIPPED: N failures in a row
    TRIPPED --> PROBATION: timeout passed (refresh)
    PROBATION --> NORMAL: 1 success
    PROBATION --> TRIPPED: 1 failure
```

### Thread Safety (Lock vs RLock)

| | `Lock` | `RLock` |
|---|---|---|
| Same thread takes it twice | ❌ deadlock | ✅ allowed |
| Other threads | wait | wait |
