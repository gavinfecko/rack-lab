# Put the project's virtualenv first, so ansible and the inventory script use it.
export PATH := $(CURDIR)/.venv/bin:$(PATH)

.PHONY: help setup up provision check test lint smoke console down

help:
	@echo "make up          build and boot the rack (3 servers + monitoring)"
	@echo "make provision   configure the servers with Ansible"
	@echo "make check       run the health check on every server"
	@echo "make test        unit tests (no Docker needed)"
	@echo "make lint        shellcheck + ansible-lint"
	@echo "make smoke       end-to-end test against the running rack"
	@echo "make console NODE=web01   root shell on a server, even if its network is down"
	@echo "make down        power everything off"

setup: .venv .lab/id_ed25519

.venv:
	python3 -m venv .venv
	.venv/bin/pip install --quiet -r requirements.txt

# One SSH key pair for the lab. The public half is baked into the server image.
.lab/id_ed25519:
	mkdir -p .lab
	ssh-keygen -q -t ed25519 -N "" -C rack-lab -f .lab/id_ed25519
	cp .lab/id_ed25519.pub node/authorized_keys

up: setup
	docker compose up --detach --build --wait

provision:
	cd ansible && ansible-playbook site.yml

check:
	tools/rackctl.py check

test:
	pytest -q

lint:
	shellcheck tools/healthcheck.sh drills/inject.sh tests/smoke.sh
	cd ansible && ansible-lint

smoke:
	tests/smoke.sh

# The lab's crash cart: goes straight to the server without using its network.
console:
	docker compose exec $(NODE) bash

down:
	docker compose down
