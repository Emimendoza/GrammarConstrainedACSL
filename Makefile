.ONESHELL:
SHELL := /usr/bin/env
.SHELLFLAGS := bash -eu -o pipefail -c

REPO ?= ggml-org/Qwen3.8-27B-GGUF
MODEL ?= Qwen3.8-27B-BF16.gguf
REVISION ?= 8ccda149192dec5f41450a402e66889e5fd25a24
QUANTS ?=  Q1_0 TQ1_0 Q2_K Q3_K_M Q4_K_M Q5_K_M Q6_K Q8_0


SUFFIX := $(lastword $(subst -, ,$(MODEL)))
BASENAME := $(MODEL:$(SUFFIX)=)

ALL_MODELS := $(addprefix models/$(BASENAME),$(QUANTS))
ALL_MODELS := $(addsuffix .gguf,$(ALL_MODELS))
export MYCMAKEFLAGS ?= -G Ninja
export VENV_DIR := $(shell pwd)/.venv
export BIN_DIR := $(shell pwd)/bin
export PATH := "$(BIN_DIR):$(PATH)"

SUBDIRS := models out

tools: tools/.installed

tools/.installed:
	$(MAKE) -C tools install
	source $(VENV_DIR)/bin/activate
	pip install huggingface_hub
	pip install requests
	pip install pandas
	pip install psutil
	pip install tqdm
	touch $@

$(SUBDIRS):
	mkdir -p $@

all-models: $(ALL_MODELS)


download-base-model: models/$(MODEL)

models/$(MODEL): tools | models
	source $(VENV_DIR)/bin/activate
	hf download $(REPO) $(MODEL) --local-dir models --revision $(REVISION)

models/$(BASENAME)%.gguf: models/$(MODEL)
	llama quantize $< $@ $* $$(nproc)

.FORCE:

out/%.json: models/$(BASENAME)%.gguf .FORCE | out
	source $(VENV_DIR)/bin/activate
	./run_test.py $< $@



.PHONY: check-upstream-acsl
check-upstream-acsl:
	$(MAKE) -C tools $@
