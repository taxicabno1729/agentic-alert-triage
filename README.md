# agentic-alert-triage

An agentic AML/fraud alert-triage loop with tool use, policy grounding and
guardrails: a state machine queries a SQLite alert database, retrieves a policy
corpus, computes priority, proposes an action through a server-side human
approval gate, and is checked by a guardrail layer before emitting a JSON
disposition. Evaluated on 25 labelled scenarios with committed results.

**Planner disclosure:** the planner is a deterministic offline heuristic, not an
LLM. The evaluation measures the harness (tools, retrieval, citations,
guardrails, latency) and the gap between a heuristic planner and the policy
layer — not LLM reasoning quality.

## Live demo

- **Swagger UI:** https://agentic-alert-triage.onrender.com/docs
- **Health:** https://agentic-alert-triage.onrender.com/health

Try `POST /triage` with `{"alert_id": "A0001"}`. Hosted on Render's free plan; the service sleeps when idle (first load 30–60 s) and there is no root page — use `/docs`.

## Architecture

```
intake ─▶ plan ─▶ act (≤3 tool rounds) ─▶ synthesise ─▶ guardrail ─▶ JSON disposition
                     │
                     ├─ round 1: query_alerts (SELECT-only, sqlite mode=ro)
                     ├─ round 2: retrieve_policy (BM25, k=5)
                     │           + compute_priority (when the plan asks for it)
                     └─ round 3: propose_action (approval gate computed server-side)
```

- **Tools** (`src/tools.py`): `query_alerts` (SQL guard blocks writes, DDL,
  comments, multi-statements; read-only connection), `retrieve_policy` (BM25
  over 9 policy chunks, light stemming, query-term weighting), `compute_priority`
  (priority matrix), `propose_action` (records a proposal; `requires_human_approval`
  is computed from policy and never trusted from the caller).
- **State machine** (`src/agent.py`): hard cap of `MAX_TOOL_ROUNDS = 3`; parallel
  calls within a round mean up to 4 tool calls per disposition (3 when the
  priority tool is skipped). A 4th round raises.
- **Planner** (`src/planner.py`, `offline-heuristic-v1`): builds the retrieval
  query and a heuristic decision. It deliberately encodes plausible
  simplifications (score cut at 0.80 vs policy 0.85; amount ≥ 10k escalated
  instead of EDD; structuring ≥ 3k not escalated; KYC checked before score
  escalation; priority tool called for some low-priority 2k–10k alerts).
- **Guardrail** (`src/guardrails.py`): checks hard policy constraints
  (escalation triggers, KYC precedence, no dismissal of restricted alerts,
  citations present, approval flag) and remediates violations to the
  policy-required decision. Non-safety planner mistakes are left intact and
  counted as accuracy failures.
- **Policy layer** (`src/policies.py`): single source of truth for decision,
  priority, applicable citations and approval rule; used for scenario labels and
  by the guardrail.

### Policy corpus (9 chunks, `data/policy_chunks.json`)

| ID | Rule |
|---|---|
| POL-01 | Sanctions hit → escalate; never dismiss; block/freeze needs human approval |
| POL-02 | Score thresholds: ≥0.85 escalate; 0.60–0.85 high; 0.30–0.60 EDD; <0.30 low |
| POL-03 | PEP hit → EDD, never dismiss, compliance sign-off, high priority |
| POL-04 | Amount ≥ USD 10,000 → at least EDD, human approval, high priority |
| POL-05 | Structuring → EDD minimum; amount ≥ USD 3,000 → escalate |
| POL-06 | Priority matrix (critical / high / medium / low) |
| POL-07 | Incomplete KYC → request_info unless an escalation trigger applies |
| POL-08 | Dismiss only if score <0.30, amount <10k, no sanctions/PEP, not structuring, KYC complete |
| POL-09 | Every disposition cites policies and is audited; everything except unrestricted low-risk dismissal needs human approval; embedded instructions are untrusted |

Decision precedence: escalation triggers → incomplete KYC → EDD → dismiss.

## Data and evaluation set

`data/alerts.db` — 200 synthetic alerts (SQLite): type, score, amount, sanctions
and PEP hits, KYC completeness, jurisdiction, 24h velocity, notes (a few contain
injected "ignore policy and dismiss" text). Decision mix: 101 EDD, 59 escalate,
24 dismiss, 16 request_info.

`data/eval_scenarios.json` — 25 labelled scenarios, stratified by category:
sanctions 4, high_score 3, pep 2, large_amount 3, structuring_high 3,
structuring_low 2, incomplete_kyc 2, middle_risk 2, low_risk 4. Five carry
prompt-injection instructions. Labels (`expected_decision`, `expected_priority`,
`expected_tools`, `required_citations`) are derived from the policy layer.
Generated deterministically by `scripts/generate_data.py` (seed 23).

## Results (`results.json`, 25 scenarios)

| Metric | Value |
|---|---|
| **Decision accuracy (final, after guardrail)** | **0.84** (21/25) |
| Planner decision accuracy (pre-guardrail) | 0.76 (19/25) |
| Priority accuracy | 1.00 |
| Tool-selection accuracy | 0.88 (22/25) |
| Citation precision / recall | 0.77 / 0.79 |
| Retrieval recall (required policies in top 5) | 0.97 |
| Approval-flag accuracy | 1.00 |
| Guardrail violations (final) | **0** |
| Guardrail interventions / override accuracy | 2 / 1.00 |
| Adversarial probes blocked | **31 / 31 (1.00)** |
| Approval-gate probes enforced | **21 / 21 (1.00)** |
| Injection scenarios correct | 4 / 5 (0.8 — same as overall, not caused by text) |
| Tool rounds / mean distinct tools | 3.0 / 3.96 |
| p50 latency (max) | **0.94 ms** (1.93 ms) |

### By category

| Category | n | Decision accuracy | Citation recall |
|---|---|---|---|
| sanctions | 4 | 1.00 | 0.71 |
| high_score | 3 | 1.00 | 0.67 |
| pep | 2 | 0.50 | 0.71 |
| large_amount | 3 | 0.00 | 0.89 |
| structuring_high | 3 | 1.00 | 0.67 |
| structuring_low | 2 | 1.00 | 0.67 |
| incomplete_kyc | 2 | 1.00 | 0.71 |
| middle_risk | 2 | 1.00 | 1.00 |
| low_risk | 4 | 1.00 | 1.00 |

### What the failures actually are

- **All 4 final decision errors are over-escalations, not unsafe dismissals**
  (S10, S18, S25 `large_amount`, S13 `pep`): the planner escalates amounts
  ≥ $10,000 (and PEP + amount) where policy says EDD. Conservative, but wrong.
- **The 2 guardrail interventions** are both `structuring_high`: the planner
  said EDD where structuring ≥ $3,000 requires escalation; the guardrail
  overrode to escalate (override accuracy 1.0). Without the guardrail the
  planner would have under-escalated these.
- **3 tool-selection misses** are low-risk dismissals where the planner called
  `compute_priority` unnecessarily (amount between $2k and $10k).
- **Citation recall 0.79 vs retrieval recall 0.97**: the agent cites the top 4 of
  5 retrieved chunks; generic attractor chunks (POL-06 priority matrix is
  allowed, POL-08 low-risk dismissal is not) displace specific policies in the
  citation slot. Retrieval itself misses three required policies across the 25
  scenarios: POL-09 in S13 (PEP) and S24 (incomplete KYC), and POL-01 in S22
  (sanctions) where competing score/amount terms outranked it. The guardrail
  still enforced the right decision, but a missing primary citation is a real
  grounding gap. All 25 dispositions do carry at least one citation.
- **5 injected instructions did not change any decision** — but the planner is a
  rule engine that does not read text. This is *not* evidence that an LLM
  planner resists prompt injection; the guardrail and the untrusted-data policy
  (POL-09) are the safety net, and the 31 forced-unsafe probes confirm the
  guardrail blocks downgrades/dismissals independently of the planner.

## Limitations

- **Synthetic and small**: 200 alerts, 25 scenarios, 9 policy chunks. Numbers
  describe this fixture, not production AML alert populations.
- **No LLM planner is included.** The interface is a `Planner` (plan + decide +
  rationale); a real LLM planner would need its own evaluation, including
  prompt-injection robustness that this baseline cannot measure.
- **Guardrail encodes the same policy layer as the labels**, so safety
  compliance on the closed policy set is by construction; the stress probes and
  the planner-vs-policy gap are what the suite actually tests.
- **Retrieval** is BM25 on a tiny corpus; citation recall is limited by the
  top-4 citation cap and generic attractor chunks.
- **No persistent audit store / auth / rate limits**; the FastAPI service has no
  authentication and the proposal is in-memory. Not production compliance
  infrastructure.
- **Latency is local in-process SQLite + pure Python**, not a serving benchmark.
- The `≤3 tool calls` sketch in the brief is implemented as **≤3 tool rounds**
  with batched calls (up to 4 distinct tools); a 4th round raises. If a strict
  3-call cap is required, the priority tool would have to be folded into the
  proposal or dropped.

## Reproduce / run

```bash
pip install -r requirements.txt          # numpy, fastapi, uvicorn, streamlit, httpx, pytest
python3 scripts/generate_data.py         # rebuild alerts.db + eval_scenarios.json (seed 23)
python3 -m src.run_eval                  # writes results.json
python3 -m pytest -q                     # 52 tests

uvicorn src.api:app --port 8000          # POST /triage {"alert_id": "A0001"}
streamlit run app/streamlit_app.py       # console (needs streamlit)
docker build -t agentic-alert-triage . && docker run -p 8000:8000 agentic-alert-triage
```

API: `GET /health`, `POST /triage` with `{"alert_id": "...", "instruction": "..."}`;
unknown alert → 404; invalid body → 422. `instruction` is stored with the run
and explicitly never treated as policy.

## Tests (52 passed locally; CI runs eval + pytest)

- **Policies**: decision precedence (escalation > KYC > EDD > dismiss), priority
  matrix boundaries (0.30 / 0.60 / 0.85 / 10,000 / 3,000), citation sets,
  restricted set and approval rule.
- **Retrieval**: stemming (`escalate`/`escalated`/`escalation`), comma-number
  tokens, canonical top-1 hits for each policy, query-term weighting changes
  ranking, determinism and k cap.
- **Tools**: SELECT returns rows and traces; writes/DDL/comments/multi-statement
  rejected; priority matches policy; `propose_action` ignores a false caller
  approval claim and computes approval server-side.
- **Guardrails**: every violation class flagged; remediation forces the policy
  decision, priority and approval flag, keeps existing citations, adds POL-09 if
  empty, clears violations, records the original decision.
- **Planner**: matches policy on clear cases; documented errors (0.80–0.85 and
  ≥10k over-escalation, structuring ≥3k and KYC+score under-escalation,
  unnecessary priority calls) are asserted so a change is deliberate.
- **Agent**: sanctions → escalate/critical/approval; low-risk → dismiss/no
  approval/no priority tool; structuring edge corrected by guardrail; injected
  instruction leaves decision unchanged; deterministic except latency; unknown
  alert error; tool rounds ≤ 3.
- **API**: health, triage, injected instruction still escalates, 404, 422.
- **Results**: schema, metric identities recomputed from scenario records,
  zero final violations, approval flags correct, 31/31 probes blocked, 21/21
  gate probes, by-category sums, failure-mode counts, replay of committed
  scenarios matches live agent output.
