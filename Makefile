NAME = stormlibpp
PKG_DIR = src/$(NAME)

.PHONY: help
help: # Display help for all Makefile commands
	@grep -E '^[a-zA-Z0-9 -]+:.*#'  Makefile | sort | while read -r l; do printf "\033[1;32m$$(echo $$l | cut -f 1 -d':')\033[00m:$$(echo $$l | cut -f 2- -d'#')\n"; done

.PHONY: change-version
change-version: # Change the version of this project (requires VERSION=#.#.#)
	pipenv run python3 scripts/changever.py $(VERSION)

.PHONY: build
build: build-stix # Build the Python package tarball and wheel
	pipenv run python3 -m build .

.PHONY: build-stix
build-stix: # Rebuild the standalone STIX import configuration
	pipenv run python3 scripts/build_stix_conf.py

.PHONY: build-storm
build-storm: # Build all Storm packages in this project
	./scripts/pkgs/build.sh

.PHONY: push-storm
push-storm: # Push all package JSON files to a Cortex (requires CORTEX=<Telepath URL>)
	./scripts/pkgs/push.sh $(CORTEX)

.PHONY: setup
setup: # Setup this project's pipenv environment
	pipenv install -d

.PHONY: install-self
install-self: # Install this project's python package using the pipenv's pip
	pipenv run pip3 install --editable .

.PHONY: docs
docs: # Build the documentation for this package
	./scripts/pkgs/copy-docs.sh
	pipenv run sphinx-apidoc -d 1 -t doc/_templates -e -M -T -f -o doc/stormlibpp $(PKG_DIR)
	pipenv run sphinx-build -b dirhtml doc/ docs/

.PHONY: clean-py
clean-py: # Clean up Python generated files
	rm -rf $(PKG_DIR)/__pycache__
	rm -rf src/*.egg-info

# Occassionally, this fails if a make release fails after this was run but before
# "dist/*" commited to git. Run "git add dist/*" and rerun make release.
.PHONY: clean
clean: clean-py # Remove build files - including a forced "git rm" of "dist/*"
	git rm -f dist/* --ignore-unmatch
	rm -rf dist
	rm -rf src/private
	git rm -f docs/* --ignore-unmatch
	rm -rf docs

.PHONY: read-docs
read-docs: # Open the package docs locally
	open docs/index.html

.PHONY: require-version
require-version:
	@test -n "$(VERSION)" || { echo "VERSION=#.#.# is required" >&2; exit 1; }

# The order matters: "change-version" needs the project's environment ("setup"), and nothing is
# changed before "clean" has run. The tests aren't run here: the Release workflow that the tag
# push starts runs them before it publishes anything.
.PHONY: release
release: require-version clean setup change-version build docs # Build a new versioned release and push it (requires VERSION=#.#.#)
	pipenv run python3 scripts/changelog.py release $(VERSION) || echo "WARNING: no CHANGELOG entries for v$(VERSION)"
	git add doc/* pyproject.toml $(PKG_DIR)/__init__.py CHANGELOG.md
	git commit -m "build: release v$(VERSION)"
	git push
	git tag -a v$(VERSION) -m "Release v$(VERSION)"
	git push origin v$(VERSION)
	$(MAKE) clean

.PHONY: tests
tests: # Run the pytest suite for this project.
	pipenv run pytest tests/

.PHONY: lint-storm
lint-storm: # Fail on Storm syntax errors in the Storm packages (Synapse's linter, E rules).
	pipenv run python3 -m synapse.tools.storm.lint --select E src/pkgs

.PHONY: pypi
pypi: # Upload all Python packages in "dist/" to PyPI.
	pipenv run python3 -m twine upload dist/*
