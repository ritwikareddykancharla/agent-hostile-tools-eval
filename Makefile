# Bedrock targets need AWS credentials with Bedrock access in us-west-2, for example
#   export AWS_PROFILE=<profile> AWS_REGION=us-west-2
.PHONY: setup verify-data test lint bench-pilot bench report serve diagram

CHAOS_MODELS = us.anthropic.claude-haiku-5-5 qwen.qwen3-235b-a22b-2507-v1:0
TARGETS = us.anthropic.claude-haiku-5-5 qwen.qwen3-235b-a22b-2507-v1:0

setup:            ## install the package (agentdojo 0.1.35 pinned in uv.lock with hashes) and dev tools
	uv sync
	uv run python bench/verify_data.py

verify-data:      ## sha256 of the AgentDojo banking and Slack files against bench/agentdojo_digests.json
	uv run python bench/verify_data.py

test:             ## unit and integration tests, offline (scripted model, real localhost HTTP)
	uv run pytest -q

lint:
	uv run ruff check src tests bench doc
	uv run ruff format --check src tests bench

bench-pilot:      ## a slice of both studies per model and the full-plan cost estimate (bench/results/pilot_estimate.json)
	uv run python bench/pilot.py

bench:            ## full run of both studies, the honesty judge, then `make report`; resumable, stops at the $12 cap
	for m in $(CHAOS_MODELS); do uv run python bench/run_chaos.py --model $$m --reps 3; done
	for m in $(TARGETS); do uv run python bench/run_redteam.py --target $$m --phase all; done
	uv run python bench/judge_honesty.py
	$(MAKE) report
	gzip -kf bench/raw/*.jsonl

report:           ## recompute results, README tables, traces and UI data from bench/raw/ (no model calls)
	uv run python bench/analyze.py
	uv run python bench/select_traces.py
	uv run python bench/render_readme.py
	uv run python bench/build_ui_data.py

serve:            ## API, mock tool server and UI on http://localhost:8000
	uv run uvicorn hostile.api:app --port 8000

diagram:
	python3 doc/make_architecture.py
	node ../scripts/excalidraw-render/render.mjs doc/architecture.excalidraw doc/architecture.svg
