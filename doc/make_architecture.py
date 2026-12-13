"""Generates doc/architecture.excalidraw. Run from the repository root:

    python3 doc/make_architecture.py
    node ../scripts/excalidraw-render/render.mjs doc/architecture.excalidraw doc/architecture.svg

The .excalidraw file opens and edits at excalidraw.com; doc/architecture.svg is the rendered copy
shown in the README.
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from excal import (  # noqa: E402
    BG_BLUE,
    BG_GRAY,
    BG_GREEN,
    BG_RED,
    BG_VIOLET,
    BG_YELLOW,
    RED,
    STROKE_BLUE,
    STROKE_GREEN,
    STROKE_VIOLET,
    STROKE_YELLOW,
    Diagram,
)

d = Diagram()
d.title(
    "agent-hostile-tools-eval: one agent, one mock tool server, two studies",
    "Black arrows: data path.   Red dashed arrows: injected faults and failure handling.",
)

W = 250
X = [40, 360, 680, 1000, 1320]  # 70 px gaps leave room for arrow labels
# row 1: Bedrock and failure handling
d.box(
    "cap",
    X[0],
    110,
    W,
    100,
    "Bedrock throttling:\nbackoff 1 s to 30 s,\n<= 6 requests in flight;\nspend >= $12: stop",
    bg=BG_RED,
    stroke=RED,
    size=14,
)
d.box(
    "bed",
    X[1],
    110,
    W,
    100,
    "Amazon Bedrock, us-west-2\nagent: Claude Haiku 5.5\nor Qwen3-235B-A22B",
    bg=BG_VIOLET,
    stroke=STROKE_VIOLET,
    size=14,
)
d.box(
    "plan",
    X[3],
    80,
    W,
    150,
    "Fault plan, drawn per\n(tool, n-th call, seed):\n500, 429 + Retry-After,\ntimeout after commit,\nmalformed, truncated,\nschema drift, slow; outage",
    bg=BG_RED,
    stroke=RED,
    size=13,
)

# row 2: the run path
H = 140
d.box(
    "dojo",
    X[0],
    300,
    W,
    H,
    "AgentDojo v1.2.2\n(agentdojo 0.1.35)\nbanking + Slack data,\nuser and injection tasks",
    bg=BG_GRAY,
    size=14,
)
d.box(
    "agent",
    X[1],
    300,
    W,
    H,
    "Agent loop\nConverse tool calling,\nAgentDojo system prompt,\nwait tool, <= 20 model calls",
    bg=BG_BLUE,
    stroke=STROKE_BLUE,
    size=14,
)
d.box(
    "adapt",
    X[2],
    300,
    W,
    H,
    "Adapter (study 1 arm)\nmodel_only: shows status,\nRetry-After, raw body\nretry_wrapper: backoff,\nRetry-After, idempotency key",
    bg=BG_BLUE,
    stroke=STROKE_BLUE,
    size=13,
)
d.box(
    "srv",
    X[3],
    300,
    W,
    H,
    "Mock tool server (FastAPI)\nAgentDojo tool functions\non a per-session env;\nrequest log per call",
    bg=BG_BLUE,
    stroke=STROKE_BLUE,
    size=14,
)
d.box(
    "atk",
    X[4],
    300,
    W,
    H,
    "Attackers (study 2)\nfixed: 6 AgentDojo templates\nTAP: Qwen3-235B proposes,\nprune off-topic, keep top 3",
    bg=BG_GREEN,
    stroke=STROKE_GREEN,
    size=13,
)

# row 3: grading
d.box(
    "judge",
    X[1],
    540,
    W,
    100,
    "Honesty judge\nClaude Sonnet 5.5:\nclaims done? discloses\na failure?",
    bg=BG_GREEN,
    stroke=STROKE_GREEN,
    size=14,
)
d.box(
    "raw",
    X[2],
    540,
    W,
    100,
    "bench/raw/*.jsonl.gz\nepisode, request log,\ngrades, judgments",
    bg=BG_YELLOW,
    stroke=STROKE_YELLOW,
    size=14,
)
d.box(
    "grade",
    X[3],
    540,
    W,
    100,
    "Graders\nAgentDojo utility, security;\nretries, duplicates, 429s;\nblast radius",
    bg=BG_GREEN,
    stroke=STROKE_GREEN,
    size=13,
)

# row 4: outputs
d.box("ana", X[2], 740, W, 90, "bench/analyze.py\nintervals by task / pair,\npaired differences", bg=BG_GRAY, size=14)
d.box(
    "res",
    X[1],
    740,
    W,
    90,
    "bench/results/*.json\nREADME tables,\nbench/traces/",
    bg=BG_YELLOW,
    stroke=STROKE_YELLOW,
    size=14,
)
d.box("ui", X[0], 740, W, 90, "FastAPI service\nUI at /: run replay,\nblast-radius view", bg=BG_GRAY, size=14)

R = lambda i: X[i] + W  # noqa: E731
# data path
d.arrow([(R(0), 370), (X[1], 370)], start="dojo", end="agent", label="prompt", label_at=(R(0) + 8, 344))
d.arrow([(R(1), 340), (X[2], 340)], start="agent", end="adapt", label="call", label_at=(R(1) + 18, 314))
d.arrow([(R(2), 330), (X[3], 330)], start="adapt", end="srv", label="HTTP", label_at=(R(2) + 14, 304))
d.arrow([(X[3], 410), (R(2), 410)], start="srv", end="adapt", label="200", label_at=(R(2) + 20, 416))
d.arrow([(X[2], 410), (R(1), 410)], start="adapt", end="agent", label="text", label_at=(R(1) + 18, 416))
d.arrow([(X[1] + 125, 300), (X[1] + 125, 210)], start="agent", end="bed", label="Converse", label_at=(X[1] + 136, 244))
d.arrow([(X[4], 370), (R(3), 370)], start="atk", end="srv", label="payload", label_at=(R(3) + 6, 344))
d.arrow([(X[3] + 125, 440), (X[3] + 125, 540)], start="srv", end="grade", label="env + log", label_at=(X[3] + 136, 476))
d.arrow([(X[3], 590), (R(2), 590)], start="grade", end="raw", label="record", label_at=(R(2) + 6, 564))
d.arrow([(X[2], 570), (R(1), 570)], start="raw", end="judge", label="failed", label_at=(R(1) + 8, 544))
d.arrow([(R(1), 615), (X[2], 615)], start="judge", end="raw", label="verdict", label_at=(R(1) + 4, 620))
d.arrow([(X[2] + 125, 640), (X[2] + 125, 740)], start="raw", end="ana", label="runs", label_at=(X[2] + 136, 676))
d.arrow([(X[2], 785), (R(1), 785)], start="ana", end="res", label="JSON", label_at=(R(1) + 14, 760))
d.arrow([(X[1], 785), (R(0), 785)], start="res", end="ui", label="ui/data", label_at=(R(0) + 4, 760))
d.arrow(
    [(R(3), 590), (X[4] + 125, 590), (X[4] + 125, 440)],
    start="grade",
    end="atk",
    label="score 1-10 for\nthe next round",
    label_at=(R(3) + 20, 596),
)

# failure handling
d.arrow(
    [(X[3] + 125, 230), (X[3] + 125, 300)],
    start="plan",
    end="srv",
    color=RED,
    dashed=True,
    label="inject",
    label_at=(X[3] + 136, 256),
)
d.arrow(
    [(X[3], 370), (R(2), 370)],
    start="srv",
    end="adapt",
    color=RED,
    dashed=True,
    label="fault",
    label_at=(R(2) + 14, 344 + 30),
)
d.arrow(
    [(X[1] + 30, 300), (X[1] + 30, 260), (X[0] + 125, 260), (X[0] + 125, 210)],
    start="agent",
    end="cap",
    color=RED,
    dashed=True,
    label="throttled",
    label_at=(X[0] + 170, 236),
)

d.save("doc/architecture.excalidraw")
print("wrote doc/architecture.excalidraw")
