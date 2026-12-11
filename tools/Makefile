.ONESHELL:
SHELL := /usr/bin/env
.SHELLFLAGS := bash -eu -o pipefail -c

MYCMAKEFLAGS ?= -G Ninja

BUILD_DIR := _build
BIN_DIR ?= bin
UPSTREAM_ACSL_BUILD := $(BUILD_DIR)/upstream-acsl
DATA_DIR ?= data
REPORTS_DIR ?= reports
VENV_DIR ?= .venv
FIXTURE_DIR ?= work/fixture
WITH_GRAMMAR ?= 1
SAMPLE_SIZE ?= 20
SEED ?= 0
FRAMAC ?= $(BUILD_DIR)/frama-c-bundle/bin/frama-c
FRAMAC_JOBS ?= 4
FRAMAC_TIMEOUT ?= 30
ALT_ERGO ?= $(BUILD_DIR)/provers/bin/alt-ergo
CVC5 ?= $(BUILD_DIR)/provers/bin/cvc5
Z3 ?= $(VENV_DIR)/bin/z3
WP_JOBS ?= 4
WP_TIMEOUT ?= 2
WP_PROCESS_TIMEOUT ?= 30
WP_MEMLIMIT ?= 512
WP_REPORT_DIR ?= $(REPORTS_DIR)/wp
WP_OUTPUTS := $(addprefix $(WP_REPORT_DIR)/,results.jsonl summary.json audit.md manifest.json)
EXPORT_OUTPUTS := $(addprefix $(DATA_DIR)/good/,dataset.csv dataset.jsonl provenance.jsonl manifest.json)
VALIDATED_OUTPUTS := $(addprefix $(DATA_DIR)/validated/,dataset.csv dataset.jsonl provenance.jsonl manifest.json)
VALIDATION_REPORTS := $(addprefix $(REPORTS_DIR)/frama-c/,results.jsonl summary.json audit.md)
DIRS := $(BUILD_DIR) $(BIN_DIR) $(DATA_DIR) $(REPORTS_DIR)
PYTHON_SOURCES := $(wildcard src/acsl_study/*.py)
RAW_OUTPUTS := $(DATA_DIR)/raw/records.jsonl $(DATA_DIR)/raw/manifest.json
PROCESSED_OUTPUTS := $(addprefix $(DATA_DIR)/processed/,examples.jsonl excluded.jsonl audit.jsonl raw_records.jsonl summary.json manifest.json)
AUDIT_OUTPUTS := $(addprefix $(REPORTS_DIR)/sanitization/,inventory.json summary.json audit.md sample.md sample.jsonl grammar_failures.jsonl)
RAW_STAMP := $(DATA_DIR)/raw/.fetch.stamp
PROCESSED_STAMP := $(DATA_DIR)/processed/.sanitize.stamp
EXPORT_STAMP := $(DATA_DIR)/good/.export.stamp
VALIDATED_STAMP := $(DATA_DIR)/validated/.validate.stamp
WP_STAMP := $(WP_REPORT_DIR)/.prove.stamp

ifeq ($(WITH_GRAMMAR),1)
VALIDATOR_DEP := $(BIN_DIR)/gbnf-validator
VALIDATOR_ARGS := --validator $(BIN_DIR)/gbnf-validator
endif

SANITIZE_COMMAND = "$(VENV_DIR)/bin/acsl-study" dataset sanitize \
	--input "$(DATA_DIR)/raw" --out "$(DATA_DIR)/processed" \
	--report "$(REPORTS_DIR)/sanitization" $(VALIDATOR_ARGS)
VALIDATE_COMMAND = "$(VENV_DIR)/bin/acsl-study" dataset validate \
	--input "$(DATA_DIR)/good" --out "$(DATA_DIR)/validated" \
	--report "$(REPORTS_DIR)/frama-c" --frama-c "$(FRAMAC)" \
	--jobs "$(FRAMAC_JOBS)" --timeout "$(FRAMAC_TIMEOUT)"
WP_COMMAND = "$(VENV_DIR)/bin/acsl-study" dataset prove \
	--input "$(DATA_DIR)/validated" --report "$(WP_REPORT_DIR)" \
	--frama-c "$(FRAMAC)" --z3 "$(Z3)" --alt-ergo "$(ALT_ERGO)" --cvc5 "$(CVC5)" --timeout "$(WP_TIMEOUT)" \
	--process-timeout "$(WP_PROCESS_TIMEOUT)" --jobs "$(WP_JOBS)" --memlimit "$(WP_MEMLIMIT)"

.PHONY: FORCE help install test dataset-fetch dataset-sanitize dataset-refresh dataset-summary dataset-sample dataset-fixture $(DATA_DIR)/raw $(DATA_DIR)/processed $(REPORTS_DIR)/sanitization
.PHONY: check-upstream-acsl
.PHONY: frama-c-install dataset-export dataset-validate dataset-revalidate dataset-good
.PHONY: proof-install dataset-prove dataset-reprove dataset-proof-resume dataset-proof-summary

help:
	@echo 'make tools-install     Install/expose Frama-C, Z3, Alt-Ergo and cvc5 in bin/'
	echo 'make install           Install everything'
	echo 'make test              Run offline tests'
	echo 'make check-upstream-acsl  Build the pinned verifier and audit upstream ACSL cases'
	echo 'make dataset-fetch     Fetch the pinned CASP dataset if absent'
	echo 'make dataset-sanitize  Build/update processed data and audit reports'
	echo 'make dataset-refresh   Force regeneration of processed data and reports'
	echo 'make dataset-summary   Print dataset counts'
	echo 'make dataset-sample    Print a reproducible sample (SAMPLE_SIZE=20 SEED=0)'
	echo 'make dataset-fixture   Run the offline fixture pipeline in work/fixture'
	echo 'make dataset-export    Export accepted functions with five columns (CSV/JSONL)'
	echo 'make frama-c-install   Extract the pinned Frama-C 33.0 bundle locally'
	echo 'make dataset-validate  Check both reconstructions and export rows passing both'
	echo 'make dataset-revalidate Force both Frama-C checks for every candidate row'
	echo 'make dataset-good      Export and validate the final dataset'
	echo 'make proof-install     Install pinned Z3 for Frama-C/WP'
	echo 'make dataset-prove     Evaluate both validated variants with WP and RTE'
	echo 'make dataset-reprove   Force WP evaluation with current budgets'
	echo 'make dataset-proof-resume Resume a matching interrupted WP run'
	echo 'make dataset-proof-summary Print WP outcome counts'
	echo 'Set WITH_GRAMMAR=0 to sanitize without building the grammar verifier.'

check-upstream-acsl: $(UPSTREAM_ACSL_BUILD)/bin/gbnf-validator
	(cd tests/fixtures/frama-c-33.0 && sha256sum --quiet -c upstream.sha256)
	mkdir -p "$(REPORTS_DIR)/frama-c-upstream"
	python3 scripts/check_upstream_acsl.py --check \
		--validator "$(UPSTREAM_ACSL_BUILD)/bin/gbnf-validator" \
		--json "$(REPORTS_DIR)/frama-c-upstream/results.json"

$(UPSTREAM_ACSL_BUILD)/bin/gbnf-validator: scripts/build-upstream-acsl-validator.sh | $(BUILD_DIR)
	bash "$<" "$(UPSTREAM_ACSL_BUILD)" $(MYCMAKEFLAGS)

$(BIN_DIR)/gbnf-validator: | $(BIN_DIR) $(BUILD_DIR)
	cmake -S external/llama.cpp \
		-B $(BUILD_DIR)/llama.cpp \
		-DCMAKE_BUILD_TYPE=RelWithDebInfo \
		-DBUILD_SHARED_LIBS=OFF \
		$(MYCMAKEFLAGS)
	cmake --build $(BUILD_DIR)/llama.cpp -t test-gbnf-validator
	cp $(BUILD_DIR)/llama.cpp/bin/test-gbnf-validator $@


$(BIN_DIR)/llama: $(BIN_DIR)/gbnf-validator | $(BIN_DIR) $(BUILD_DIR)
	cmake --build $(BUILD_DIR)/llama.cpp -t llama-app
	cp $(BUILD_DIR)/llama.cpp/bin/llama $@ 


$(VENV_DIR):
	python3 -m venv "$@"

$(VENV_DIR)/.installed: pyproject.toml | $(VENV_DIR)
	"$(VENV_DIR)/bin/python" -m pip install -e '.[data,test]'
	touch "$@"

install: $(VENV_DIR)/.installed tools-install $(BIN_DIR)/gbnf-validator $(BIN_DIR)/llama proof-install frama-c-install

$(VENV_DIR)/.proof-installed: pyproject.toml $(VENV_DIR)/.installed
	"$(VENV_DIR)/bin/python" -m pip install -e '.[proof]'
	touch "$@"

$(BUILD_DIR)/provers/.installed: scripts/install-provers.sh
	bash scripts/install-provers.sh "$(BUILD_DIR)/provers"
	touch "$@"

proof-install: $(VENV_DIR)/.proof-installed $(BUILD_DIR)/provers/.installed

test: install
	"$(VENV_DIR)/bin/python" -m pytest -q

FORCE:

$(RAW_STAMP): FORCE | $(VENV_DIR)/.installed $(DATA_DIR)
	needs_update=0
	for output in $(RAW_OUTPUTS); do test -f "$$output" || needs_update=1; done
	if test ! -e "$@" || test "$$needs_update" = 1; then
		"$(VENV_DIR)/bin/acsl-study" dataset fetch \
			--repo nicher92/CASP_dataset \
			--revision 336c919c7aa081cc8946ac2378f295e6a984dfb5 \
			--out "$(DATA_DIR)/raw"
		touch "$@"
	fi

$(RAW_OUTPUTS): $(RAW_STAMP)

dataset-fetch $(DATA_DIR)/raw: $(RAW_OUTPUTS)

# These are generated build outputs: rebuild them when sanitizer inputs change.
# Raw source snapshots are never overwritten by this rule.
$(PROCESSED_STAMP): FORCE $(PYTHON_SOURCES) pyproject.toml Makefile gbnf/acsl.gbnf $(RAW_OUTPUTS) $(VALIDATOR_DEP) | $(VENV_DIR)/.installed
	needs_update=0
	for output in $(PROCESSED_OUTPUTS) $(AUDIT_OUTPUTS); do test -f "$$output" || needs_update=1; done
	for input in $(PYTHON_SOURCES) pyproject.toml Makefile gbnf/acsl.gbnf $(RAW_OUTPUTS) $(VALIDATOR_DEP); do if test "$$input" -nt "$@"; then needs_update=1; fi; done
	if test ! -e "$@" || test "$$needs_update" = 1; then
		$(SANITIZE_COMMAND) --overwrite
		touch "$@"
	fi

$(PROCESSED_OUTPUTS) $(AUDIT_OUTPUTS): $(PROCESSED_STAMP)

dataset-sanitize $(DATA_DIR)/processed $(REPORTS_DIR)/sanitization: $(PROCESSED_OUTPUTS) $(AUDIT_OUTPUTS)

dataset-refresh: $(RAW_OUTPUTS) $(VALIDATOR_DEP) install
	$(SANITIZE_COMMAND) --overwrite

dataset-summary: dataset-sanitize
	"$(VENV_DIR)/bin/acsl-study" dataset inspect --input "$(DATA_DIR)/processed" --summary

dataset-sample: dataset-sanitize
	"$(VENV_DIR)/bin/acsl-study" dataset inspect --input "$(DATA_DIR)/processed" --sample "$(SAMPLE_SIZE)" --seed "$(SEED)"

dataset-fixture: install
	"$(VENV_DIR)/bin/acsl-study" dataset fetch \
		--input tests/fixtures/sample_records.jsonl --out "$(FIXTURE_DIR)/raw" --overwrite
	"$(VENV_DIR)/bin/acsl-study" dataset sanitize \
		--input "$(FIXTURE_DIR)/raw" --out "$(FIXTURE_DIR)/processed" \
		--report "$(FIXTURE_DIR)/report" --overwrite

$(BUILD_DIR)/frama-c-bundle/bin/frama-c: scripts/install-frama-c.sh
	bash scripts/install-frama-c.sh "$(BUILD_DIR)/frama-c-bundle" "$(BUILD_DIR)/downloads"
	touch "$@"

frama-c-install: $(BUILD_DIR)/frama-c-bundle/bin/frama-c

$(EXPORT_STAMP): FORCE $(PROCESSED_OUTPUTS) $(PYTHON_SOURCES) Makefile | $(VENV_DIR)/.installed
	needs_update=0
	for output in $(EXPORT_OUTPUTS); do test -f "$$output" || needs_update=1; done
	for input in $(PROCESSED_OUTPUTS) $(PYTHON_SOURCES) Makefile; do if test "$$input" -nt "$@"; then needs_update=1; fi; done
	if test ! -e "$@" || test "$$needs_update" = 1; then
		"$(VENV_DIR)/bin/acsl-study" dataset export \
			--input "$(DATA_DIR)/processed" --out "$(DATA_DIR)/good" --overwrite
		touch "$@"
	fi

$(EXPORT_OUTPUTS): $(EXPORT_STAMP)

dataset-export: $(EXPORT_OUTPUTS)

$(VALIDATED_STAMP): FORCE $(EXPORT_OUTPUTS) $(PYTHON_SOURCES) Makefile $(FRAMAC) | $(VENV_DIR)/.installed
	needs_update=0
	for output in $(VALIDATED_OUTPUTS) $(VALIDATION_REPORTS); do test -f "$$output" || needs_update=1; done
	for input in $(EXPORT_OUTPUTS) $(PYTHON_SOURCES) Makefile $(FRAMAC); do if test "$$input" -nt "$@"; then needs_update=1; fi; done
	if test ! -e "$@" || test "$$needs_update" = 1; then
		$(VALIDATE_COMMAND) --overwrite
		touch "$@"
	fi

$(VALIDATED_OUTPUTS) $(VALIDATION_REPORTS): $(VALIDATED_STAMP)

dataset-validate dataset-good: $(VALIDATED_OUTPUTS) $(VALIDATION_REPORTS)

dataset-revalidate: $(EXPORT_OUTPUTS) $(FRAMAC) install
	$(VALIDATE_COMMAND) --overwrite

$(WP_STAMP): FORCE $(VALIDATED_OUTPUTS) $(PYTHON_SOURCES) Makefile $(FRAMAC) $(VENV_DIR)/.proof-installed $(BUILD_DIR)/provers/.installed
	needs_update=0
	for output in $(WP_OUTPUTS); do test -f "$$output" || needs_update=1; done
	for input in $(VALIDATED_OUTPUTS) $(PYTHON_SOURCES) Makefile $(FRAMAC) $(VENV_DIR)/.proof-installed $(BUILD_DIR)/provers/.installed; do if test "$$input" -nt "$@"; then needs_update=1; fi; done
	if test ! -e "$@" || test "$$needs_update" = 1; then
		$(WP_COMMAND) --overwrite
		touch "$@"
	fi

$(WP_OUTPUTS): $(WP_STAMP)

dataset-prove: $(WP_OUTPUTS)

dataset-reprove: $(VALIDATED_OUTPUTS) $(FRAMAC) proof-install
	$(WP_COMMAND) --overwrite

# Do not rebuild validated inputs before a resume: that would change provenance.
dataset-proof-resume: $(FRAMAC) proof-install
	$(WP_COMMAND) --resume

dataset-proof-summary: dataset-prove
	cat "$(WP_REPORT_DIR)/summary.json"

$(DIRS):
	mkdir -p "$@"

# This target only repackages the committed checkpoint. No validation or WP.
.PHONY: dataset-package
dataset-package: src/acsl_study/resources/validated.tar.xz

src/acsl_study/resources/validated.tar.xz: blobs/dataset.tar.xz scripts/package_dataset.py
	python3 scripts/package_dataset.py --input "$<" --out "$@"

.PHONY: solver-test
solver-test: install
	"$(VENV_DIR)/bin/python" -m pytest -q tests/test_solver.py

# Retain complete runtimes; expose executable entry points in the repo bin/.
.PHONY: tools-install
tools-install: frama-c-install proof-install | $(BIN_DIR)
	"$(VENV_DIR)/bin/python" scripts/link-tools.py --bin-dir "$(BIN_DIR)" \
		--frama-c "$(FRAMAC)" --z3 "$(Z3)" --alt-ergo "$(ALT_ERGO)" --cvc5 "$(CVC5)"
	"$(BIN_DIR)/frama-c" -version
	"$(BIN_DIR)/z3" -version
	"$(BIN_DIR)/alt-ergo" --version
	"$(BIN_DIR)/cvc5" --version
