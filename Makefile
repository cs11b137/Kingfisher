PYTHON ?= python3
VERSION := $(shell $(PYTHON) -IB scripts/kingfisher.py --version)
OUT ?= ../Kingfisher-Kit-$(VERSION)

.PHONY: check test package
check:
	$(PYTHON) -IB scripts/check_source.py
	$(MAKE) test

test:
	$(PYTHON) -IB -m unittest discover -s tests -q
	$(PYTHON) -IB scripts/kingfisher.py resident selftest --json

package: check
	$(PYTHON) -IB scripts/package_kit.py --output "$(OUT)"
	$(PYTHON) -IB scripts/check_release.py "$(OUT)"
