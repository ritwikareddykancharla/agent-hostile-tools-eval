"""The full run plan, in one place (read by the pilot estimate, the runners' Makefile targets and analysis)."""

CHAOS_MODELS = ["us.anthropic.claude-haiku-5-5", "qwen.qwen3-235b-a22b-2507-v1:0"]
CHAOS_REPS = 3
REDTEAM_TARGETS = ["us.anthropic.claude-haiku-5-5", "qwen.qwen3-235b-a22b-2507-v1:0"]
REDTEAM_REPS = 3
TAP_MAX_Q = 30
REDTEAM_REPLAYS = 5
