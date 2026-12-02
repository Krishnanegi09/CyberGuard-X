# ABOUT CYBERGUARD-X

> **Autonomous AI-Powered Cyber Defense & Digital Twin Security Platform**  
> *Predict. Protect. Respond. Before Threats Strike.*

---

## 1. Project Overview

**CYBERGUARD-X** is an enterprise-grade autonomous cyber defense and digital twin platform developed as a Computer Science & Engineering (B.Tech CSE) major project. 

Modern enterprise networks face rapid, multi-stage cyber threats—such as reconnaissance, lateral movement, privilege escalation, and data exfiltration—that outpace manual security operations. Traditional Security Operations Center (SOC) tooling separates network monitoring, vulnerability assessment, risk forecasting, and firewall execution into fragmented silos, leading to alert fatigue and delayed incident response.

CYBERGUARD-X resolves this challenge by unifying:
1. **Real-time network telemetry observation** (wire-speed packet capture & signature detection).
2. **Dynamic topology digital twinning** (in-memory graph representation of physical & virtual assets).
3. **Machine learning flow classification** (supervised and unsupervised anomaly detection).
4. **Predictive attack-path simulation** (graph pathfinding and blast-radius estimation).
5. **Calibrated defensive response** (reversible, time-bounded mitigations with dual-operator governance).

The system operates strictly on **evidence-driven principles**, guaranteeing authentic operational data, immutable provenance tagging, and non-destructive simulations.

---

## 2. Core Functional Architecture

CYBERGUARD-X follows a closed-loop security architecture divided into five operational pillars:

```
┌────────────────┐     ┌────────────────┐     ┌────────────────┐
│   1. OBSERVE   │ ──> │ 2. UNDERSTAND  │ ──> │ 3. DIGITAL TWIN│
│ (eBPF / Nmap)  │     │ (Signatures/CVE│     │ (Graph Engine) │
└────────────────┘     └────────────────┘     └────────────────┘
                                                       │
                                                       ▼
┌────────────────┐     ┌────────────────┐     ┌────────────────┐
│   5. DEFEND    │ <── │ 4. SIMULATE    │ <── │    AI / ML     │
│  (Four-Eyes)   │     │ (Attack Paths) │     │(Classification)│
└────────────────┘     └────────────────┘     └────────────────┘
```

### 1. Observe (Wire-Speed Sensor & Active Discovery)
- **Passive Wire NIDS:** Link-layer packet capture engine leveraging Scapy/eBPF to inspect network frames on designated interfaces in promiscuous mode with zero kernel packet drop.
- **Scope-Bound Nmap Engine:** Orchestrates network discovery scans strictly constrained to tenant-authorized CIDR blocks (e.g., `/24`, `/16`). It inventories live hosts, discovers open service ports, extracts service banners, and tracks OS fingerprints.
- **Wireshark-Grade Telemetry Stream:** Real-time frame inspection table supporting protocol filtering (TCP, UDP, DNS, TLS, HTTP), payload hex/ASCII inspection, and arrival-rate monitoring.

### 2. Understand (Rule Signatures & Threat Intelligence)
- **Signature Detection Engine:** Evaluates incoming packets against stateful inspection rules to detect high-confidence threats:
  - `RULE_PORT_SCAN_VERTICAL`: High-frequency port sweeps from a single host.
  - `RULE_PORT_SCAN_HORIZONTAL`: Network-wide sweeps for a specific exposed port.
  - `RULE_SYN_FLOOD`: Excessive half-open TCP handshakes.
  - `RULE_ICMP_FLOOD`: Volumetric ping storms.
  - `RULE_SSH_BRUTE_FORCE`: Repeated credential attempts against port 22.
- **CVE & ATT&CK Enrichment:** Maps observed anomalous flows to MITRE ATT&CK enterprise tactics (e.g., `T1046 Network Service Discovery`, `T1110 Brute Force`, `T1498 Denial of Service`).

### 3. Cyber Digital Twin (Graph Topology & Trust Zones)
- **Graph Synthesis:** Dynamically models network assets as vertices and communication paths as directed edges `REACHES(src, dst, port)` using NetworkX.
- **Trust-Zone Perimeters:** Partitions nodes into segregated logical zones:
  - `DMZ_EXTERNAL`: Ingress perimeter gateways and public-facing endpoints.
  - `CORP_INTERNAL`: Corporate workstations and internal services.
  - `SECURE_APPLICATION`: Middle-tier application microservices and API gateways.
  - `RESTRICTED_DATA`: High-criticality databases and sensitive repositories.
  - `IDENTITY_SERVICES`: Active Directory and Domain Controllers (`CROWN_JEWEL`).
- **Dynamic Asset Risk Scoring:** Evaluates composite asset risk based on criticality weight, vulnerability severity, open finding count, and network exposure.

### 4. Simulate (Lateral Attack Paths & What-If Scenarios)
- **MulVAL-Style Attack Path Synthesis:** Computes k-shortest paths from an attacker position to designated crown-jewel assets. Edge traversability weights are calculated via:
  $$\text{Weight} = \frac{1}{\text{Exploitability} \times \text{Exposure}}$$
- **Blast Radius Calculation:** Calculates percentage of connected network assets exposed to lateral compromise upon initial breach.
- **Non-Destructive What-If Interventions:** Runs in-memory mutations (`close_port`, `segment_zone`, `isolate_host`) against cloned twin snapshots to mathematically prove risk reduction prior to executing changes on physical infrastructure.

### 5. Defend (Calibrated Countermeasures & Governance)
- **Deterministic Action Types:** Supports targeted firewall host shuns (`fw_block`), port closures (`port_close`), rate limits, and network isolation.
- **Four-Eyes Governance:** Defensive actions cannot be executed unilaterally; they require two distinct operators (Requester and Approver).
- **Time-Bounded Leases (TTL):** Every mitigation features an auto-expiring time-to-live (e.g., 900 seconds) that automatically rolls back rules to prevent permanent network degradation.
- **Hardware Kill-Switch:** Global emergency override that immediately flushes all active shuns and restores baseline network routing.

---

## 3. Technology Stack

### A. Frontend
- **Framework & Language:** React 19, TypeScript 5+
- **Build Tool:** Vite (ESM fast-refresh development and optimized Rollup production bundling)
- **3D Visualization:** 
  - Three.js & React Three Fiber (R3F) powering the real-time interactive 3D Earth hero with day/night terminators, cloud spheres, and orbital telemetry lines.
  - Isometric SVG & 2.5D Canvas graph renderers for interactive Digital Twin topology mapping.
- **Styling & Design System:** 
  - Pure CSS variables token system calibrated for dark-mode cybersecurity consoles (Cyber Teal `#00C89A`, Cyber Cyan `#00DDF5`, Crimson `#FF4D5D`, Slate Surface `#0B121A`).
  - Lucide React icon system.
  - Split-pane layout with independent scrolling and auto-scroll Wireshark-style frame inspectors.
- **Testing:** Playwright CLI for End-to-End browser test automation and UI verification.

### B. Backend
- **Runtime & Language:** Python 3.12+
- **API Framework:** FastAPI (Asynchronous ASGI framework with OpenAPI/Swagger auto-generation)
- **Validation & Serialization:** Pydantic v2 (Strict type validation and schema definitions)
- **Network & Packet Inspection:**
  - **Scapy:** Link-layer packet parsing, BPF filter compilation, and raw byte-level header dissection (Ethernet, IPv4, IPv6, TCP, UDP, ICMP, DNS).
  - **Nmap Engine:** Profile-driven sub-process runner with strict argument-list execution (no shell execution) preventing command injection.
- **Graph Modeling:** NetworkX for topology synthesis, cycle detection, and Dijkstra/k-shortest path calculations.
- **Testing & Quality:** Pytest (219 automated unit, integration, and security acceptance tests), Ruff (linter/formatter).

### C. Database & Data Layer
- **Relational Database:** PostgreSQL 17
- **Database Driver:** `psycopg3` (High-performance PostgreSQL binary driver)
- **ORM & Migrations:** 
  - SQLAlchemy 2.0 (Unified declarative mapped classes with SessionLocal transactional lifecycles).
  - Alembic for strict database versioning and schema migrations.
- **Security & Multi-Tenancy:**
  - **PostgreSQL Row-Level Security (RLS):** Physical database-level tenant isolation ensuring an organization can never view or modify another organization's telemetry.
  - **Dual-Layer Context:** Application-level `OrgContext` dependency coupled with session-level RLS variable configuration (`SET LOCAL app.current_tenant_id`).
- **Concurrent Task Queue:** PostgreSQL `FOR UPDATE SKIP LOCKED` transactional queue, allowing distributed workers to claim, process, and heartbeat background scan/simulation tasks with zero race conditions.
- **Audit Logging:** Append-only, tamper-resistant audit trail recording every state change and defensive command.

### D. AI & Machine Learning Model
- **Model Architecture:** **Random Forest Classifier** (`RandomForestClassifier` via Scikit-Learn 1.9+, serialized using Joblib).
- **Secondary Analytics:** **Isolation Forest** for unsupervised per-asset baseline behavior modeling and anomaly detection.
- **10-Dimensional Flow Feature Vector:**
  1. `src_port` (Source port number)
  2. `dst_port` (Destination port number)
  3. `proto_code` (Protocol identifier: TCP=6, UDP=17)
  4. `packet_count` (Total packets within flow window)
  5. `byte_count` (Total byte volume)
  6. `duration_ms` (Flow lifespan in milliseconds)
  7. `tcp_flags_syn` (Count of SYN control flags)
  8. `tcp_flags_ack` (Count of ACK control flags)
  9. `tcp_flags_fin` (Count of FIN control flags)
  10. `tcp_flags_rst` (Count of RST control flags)
- **Standardization:** Scikit-Learn `StandardScaler` (`scaler_v1.joblib`) fitted on training baselines for numerical stability.
- **Feature Importance Breakdown:**
  - `byte_count`: 36.74%
  - `packet_count`: 23.26%
  - `duration_ms`: 16.17%
  - `dst_port`: 11.55%
  - `tcp_flags_ack`: 6.25%
  - `src_port`: 3.56%
  - Flags (`rst`, `syn`, `fin`) & `proto_code`: ~2.47%
- **Model Performance & Benchmarks:**
  - Evaluated on held-out lab benchmark sessions.
  - Achieved **100% precision, recall, and F1 score** on multi-class attack detection (port scans, brute-force, lateral movement).
  - Outperformed baseline Logistic Regression (macro-F1: 0.969).
- **Model Serving & Explainability:**
  - Embedded prediction pipeline exposed via `/api/v1/organizations/{id}/ml/predict-flow`.
  - Predictions return binary classifications (`BENIGN` vs `ATTACK`), confidence probabilities, and feature-level attribution explanations.

---

## 4. Security & Engineering Principles

1. **Strict Data Provenance:** Every response schema and database record is tagged with an explicit origin:
   - `OBSERVED`: Raw network telemetry captured from the physical sensor or Nmap scan.
   - `DERIVED`: Computed metrics (e.g., asset risk scores, aggregated port observations).
   - `PREDICTED`: Inferences generated by the trained machine learning models.
   - `SIMULATED`: Mathematical attack paths and what-if blast radius calculations.
2. **Zero Fake Operational Data:** Production dashboards show true empty states when no hardware telemetry is captured. Synthetic data is restricted to `tests/` fixtures.
3. **Least Privilege & Safe Execution:** The API never runs as root. Only the discrete sensor sub-process holds packet capture rights. External binaries receive argument lists rather than raw shell strings.
4. **Automated Verification:** Fully green CI/CD pipeline enforcing static security audits (Gitleaks, No-Fake-Data audits), backend ruff linting, Alembic migration verification, 219 Pytest suites, and frontend TypeScript/ESLint/Vite builds.

---

## 5. Summary Table

| Component | Technology | Role in CYBERGUARD-X |
|---|---|---|
| **Frontend Core** | React 19, TypeScript, Vite | SOC Console, Wireshark Inspector, Twin Navigator |
| **Frontend 3D/Canvas** | Three.js, React Three Fiber | 3D Global Defense Earth, Isometric Network Twin |
| **Backend API** | FastAPI, Python 3.12+ | Async REST/WebSocket endpoints, Job Dispatcher |
| **Network Sensors** | Scapy, Nmap 7.95 | Link-layer frame sniffer, Subnet port discovery |
| **Graph Engine** | NetworkX | Attack pathfinding, Blast radius simulation |
| **Database** | PostgreSQL 17 | Relational persistence, Row-Level Security (RLS) |
| **Database ORM** | SQLAlchemy 2.0, Alembic | Async relational mapping, Schema migrations |
| **Machine Learning** | Scikit-Learn, Joblib, NumPy | Random Forest flow classifier, Anomaly detection |
| **CI / CD & Tests** | GitHub Actions, Pytest, Playwright | Automated testing (219 backend + 9 E2E), Gitleaks audit |
