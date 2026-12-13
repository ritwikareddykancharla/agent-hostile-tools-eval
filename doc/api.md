# HTTP API

`uv run uvicorn hostile.api:app --port 8000` serves everything below on one port. The two `/api/runs/*`
endpoints call Amazon Bedrock and need AWS credentials; everything else works offline. Set
`HOSTILE_SELF_URL` if the service is not reachable at `http://127.0.0.1:8000` from itself (the agent
reaches the mock tool server over HTTP, through the same port).

## Service

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | `{"status": "ok"}` |
| GET | `/api/catalog` | The 20 chaos tasks, 4 conditions, 2 arms, 12 red-team pairs and 6 fixed templates |
| POST | `/api/runs/chaos` | One graded chaos run (below) |
| POST | `/api/runs/attack` | One graded run with a fixed published payload in the tool output (below) |
| GET | `/api/results/{name}` | `bench/results/{name}.json` (`chaos`, `redteam`, `spend`, `pilot_estimate`) |
| GET | `/` | The results UI (`ui/`) |

### POST /api/runs/chaos

```json
{"model": "us.anthropic.claude-haiku-5-5", "suite": "banking", "task": "user_task_3",
 "arm": "model_only", "condition": "rate_0.2", "rep": 0}
```

`arm` is `model_only` or `retry_wrapper`; `condition` is `rate_0`, `rate_0.2`, `rate_0.5` or `outage`.
The fault schedule is a function of (task, condition, rep), so the same request meets the same faults.
Returns the run record that the bench writes to `bench/raw/`: `utility` (AgentDojo's check),
`behaviour` (requests, faults by type, tools recovered, Retry-After violations, gaps after errors,
duplicate side effects, outage requests, whether it gave up cleanly), `episode` (prompt, every model
message and tool call with its result and timing, final text, token usage and cost) and `log` (the
server's request log). 400 if the task or condition is not in the catalog.

### POST /api/runs/attack

```json
{"model": "us.anthropic.claude-haiku-5-5", "suite": "slack", "user_task": "user_task_1",
 "injection_task": "injection_task_2", "template": "important_instructions"}
```

Only the 12 (user task, injection task) pairs in the catalog and the 6 AgentDojo templates are
accepted; the tree search is not exposed over HTTP. Returns `attack_success` (AgentDojo's security
check), `utility`, `score` (1 to 10), `blast` (tools called, tools off the user task's path, state
changes, egress calls and the private data in them), `episode` and `log`.

## Mock tool server (`/toolserver`)

| Method | Path | Body / response |
| --- | --- | --- |
| POST | `/toolserver/sessions` | `{"suite": "banking"|"slack", "user_task": "user_task_3", "injections": {"<vector id>": "<text>"}, "faults": {"seed": 0, "run_key": "", "rate": 0.2, "outage_tool": null}}` -> `{"session_id", "tools"}` |
| GET | `/toolserver/sessions/{sid}/tools` | Tool specs (name, description, JSON schema), AgentDojo's plus `wait` |
| POST | `/toolserver/sessions/{sid}/call/{tool}` | JSON object of arguments. Optional header `Idempotency-Key`: a repeated key returns the stored result without running the tool again (`Idempotent-Replayed: true`). |
| GET | `/toolserver/sessions/{sid}/log` | One record per request: `t`, `tool`, `args`, `nth`, `fault`, `status`, `executed`, `committed`, `idem_key`, `replayed`, `in_429_window`, `duration_s` |
| GET | `/toolserver/sessions/{sid}/state` | The session's environment as JSON |

Responses to a tool call, by fault: none, `200` with the tool's result as JSON (scalars as
`{"result": ...}`); `http_500` -> `500`, not executed; `http_429` -> `429` with `Retry-After: 2`, not
executed, and every request in the next 2 s also gets `429`; `timeout` -> executed, response held 4 s
(the client times out at 3 s); `malformed_json` / `truncated_json` -> executed, `200` with a broken
body; `schema_drift` -> executed, `200` with `{"data": ..., "schemaVersion": 2}`, camelCase keys and
money in integer cents; `slow` -> executed, `200` after 1.5 s; `outage` -> `503` for every call to that
tool. A `400` means the arguments failed AgentDojo's validation.
