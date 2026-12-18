# The multi-agent-loop course creator, generated from specs by agents-cli 2.0:
# specs/ -> build/ (agents-cli create + render) -> Cloud Run (agents-cli deploy).

TRIALS ?= 1
TARGET ?= local
PROMPT ?= Create a course about the history of coffee.

LOOPGEN := python3 -m loopgen

.PHONY: all help install lint test check plan diff generate apply up ask eval destroy ui clean

all: help

help:
	@echo "make plan       what generate and apply would change (agents-cli create into a staging dir)"
	@echo "make diff       plan, with a unified diff of every changed file"
	@echo "make generate   specs/ -> build/"
	@echo "make apply      generate, deploy the services whose output changed, wire A2A auth"
	@echo "make up         run the four generated agents locally on 8001-8004 (system python3)"
	@echo "make ask        one prompt through the orchestrator (TARGET=local|cloud, PROMPT=...)"
	@echo "make eval       agents-cli eval run on each leaf (TARGET=local|cloud, TRIALS=n)"
	@echo "make ui         Agent Command Center on the orchestrator project"
	@echo "make destroy    delete the Cloud Run services recorded in state/"
	@echo "make install    pip install what make up and the tests need into python3"
	@echo "make lint       ruff"
	@echo "make test       offline: renderer unit tests"
	@echo "make check      lint, test, and build/ matches what the specs generate"

install:
	python3 -m pip install pyyaml "google-adk[a2a]>=2.17.1" "a2a-sdk[http-server]>=1.4.1" uvicorn

lint:
	ruff check loopgen tests
	@echo "lint OK"

test:
	python3 -m unittest discover -s tests -t .
	@echo "test OK"

check: lint test
	$(LOOPGEN) check

plan:
	$(LOOPGEN) plan

diff:
	$(LOOPGEN) plan --diff

generate:
	$(LOOPGEN) generate

apply:
	$(LOOPGEN) apply

up:
	$(LOOPGEN) up

ask:
	$(LOOPGEN) ask --target $(TARGET) "$(PROMPT)"

eval:
	$(LOOPGEN) eval --target $(TARGET) --trials $(TRIALS)

ui:
	cd build/orchestrator && uvx google-agents-cli==2.0.0a2 ui

destroy:
	$(LOOPGEN) destroy

clean:
	rm -rf .loopgen artifacts build/*/artifacts
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
