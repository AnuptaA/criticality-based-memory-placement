# Build all project binaries into build/.
# Variables (override on the command line or via tools/env.sh):
#   FAISS_CLEAN  install dir of the unpatched FAISS build (timed runs)
#   FAISS_TRACE  install dir of the trace-patched build (traces only)
#   FAISS_OPT_LEVEL  generic | avx2 | avx512 | dd  (selects the library name)
#   ARCH_FLAGS   extra compiler flags (default: -mavx2 -mfma for avx2)
FAISS_ROOT ?= $(HOME)/faiss
FAISS_CLEAN ?= $(FAISS_ROOT)/install-clean
FAISS_TRACE ?= $(FAISS_ROOT)/install-trace
FAISS_OPT_LEVEL ?= generic

ifeq ($(FAISS_OPT_LEVEL),avx2)
  FAISS_LIBNAME := faiss_avx2
  ARCH_FLAGS ?= -mavx2 -mfma -mf16c -mpopcnt
else ifeq ($(FAISS_OPT_LEVEL),avx512)
  FAISS_LIBNAME := faiss_avx512
  ARCH_FLAGS ?= -mavx2 -mfma -mf16c -mpopcnt -mavx512f -mavx512cd -mavx512vl -mavx512dq -mavx512bw
else ifeq ($(FAISS_OPT_LEVEL),sve)
  FAISS_LIBNAME := faiss_sve
  ARCH_FLAGS ?=
else
  FAISS_LIBNAME := faiss
  ARCH_FLAGS ?=
endif

B := build
CXX ?= g++
CXXFLAGS := -std=c++20 -O2 -g -fopenmp -Wall -Wno-sign-compare -Wno-unused-function $(ARCH_FLAGS)
GIT_COMMIT := $(shell git rev-parse HEAD 2>/dev/null || echo unknown)$(shell git diff --quiet HEAD -- src 2>/dev/null || echo -dirty)
LDLIBS := -lopenblas -lnuma -lpthread -fopenmp

define faiss_defs
-I$(1)/include -DGIT_COMMIT='"$(GIT_COMMIT)"' -DFAISS_FLAVOR='"$(2)"' \
-DFAISS_LIB_PATH='"$(1)/lib/lib$(FAISS_LIBNAME).a"' \
-DFAISS_LIB_SHA256='"$(shell cat $(1)/lib_sha256.txt 2>/dev/null || echo unknown)"' \
-DFAISS_OPT_LEVEL_STR='"$(FAISS_OPT_LEVEL)"'
endef
CLEAN_DEFS := $(call faiss_defs,$(FAISS_CLEAN),clean)
TRACE_DEFS := $(call faiss_defs,$(FAISS_TRACE),trace)
CLEAN_LIB := $(FAISS_CLEAN)/lib/lib$(FAISS_LIBNAME).a
TRACE_LIB := $(FAISS_TRACE)/lib/lib$(FAISS_LIBNAME).a

HDRS := src/common.h src/faiss_info.h src/numa_place.h src/perf_ctl.h
PLACE_SRC := src/numa_place.cpp src/perf_ctl.cpp

CLEAN_BINS := $(B)/hnsw_run $(B)/build_index $(B)/search_ids_clean $(B)/knn_exact $(B)/graph_dump
TRACE_BINS := $(B)/trace_access $(B)/search_ids_trace
TEST_BINS := $(B)/pebs_synth $(B)/t11_convert $(B)/vecs_info $(B)/chase

.PHONY: all clean
all: $(CLEAN_BINS) $(TRACE_BINS) $(TEST_BINS)

$(B):
	mkdir -p $(B)

$(B)/hnsw_run: src/hnsw_run.cpp $(PLACE_SRC) $(HDRS) $(CLEAN_LIB) | $(B)
	$(CXX) $(CXXFLAGS) $(CLEAN_DEFS) -o $@ src/hnsw_run.cpp $(PLACE_SRC) $(CLEAN_LIB) $(LDLIBS)
$(B)/build_index: src/build_index.cpp $(PLACE_SRC) $(HDRS) $(CLEAN_LIB) | $(B)
	$(CXX) $(CXXFLAGS) $(CLEAN_DEFS) -o $@ src/build_index.cpp $(PLACE_SRC) $(CLEAN_LIB) $(LDLIBS)
$(B)/search_ids_clean: src/search_ids.cpp $(PLACE_SRC) $(HDRS) $(CLEAN_LIB) | $(B)
	$(CXX) $(CXXFLAGS) $(CLEAN_DEFS) -o $@ src/search_ids.cpp $(PLACE_SRC) $(CLEAN_LIB) $(LDLIBS)
$(B)/knn_exact: src/knn_exact.cpp $(PLACE_SRC) $(HDRS) $(CLEAN_LIB) | $(B)
	$(CXX) $(CXXFLAGS) $(CLEAN_DEFS) -o $@ src/knn_exact.cpp $(PLACE_SRC) $(CLEAN_LIB) $(LDLIBS)
$(B)/graph_dump: src/graph_dump.cpp $(PLACE_SRC) $(HDRS) $(CLEAN_LIB) | $(B)
	$(CXX) $(CXXFLAGS) $(CLEAN_DEFS) -o $@ src/graph_dump.cpp $(PLACE_SRC) $(CLEAN_LIB) $(LDLIBS)

$(B)/trace_access: src/trace_access.cpp $(PLACE_SRC) $(HDRS) $(TRACE_LIB) | $(B)
	$(CXX) $(CXXFLAGS) $(TRACE_DEFS) -o $@ src/trace_access.cpp $(PLACE_SRC) $(TRACE_LIB) $(LDLIBS)
$(B)/search_ids_trace: src/search_ids.cpp $(PLACE_SRC) $(HDRS) $(TRACE_LIB) | $(B)
	$(CXX) $(CXXFLAGS) $(TRACE_DEFS) -DTRACE_BUILD -o $@ src/search_ids.cpp $(PLACE_SRC) $(TRACE_LIB) $(LDLIBS)

# Pointer-chase latency probe and test helpers (no FAISS).
$(B)/chase: src/chase.c | $(B)
	$(CC) -O2 -Wall -o $@ $< -lnuma
$(B)/pebs_synth: tests/pebs_synth.c | $(B)
	$(CC) -O1 -g -Wall -o $@ $< -lnuma
$(B)/t11_convert: tests/t11_convert.cpp src/numa_place.cpp src/numa_place.h src/common.h | $(B)
	$(CXX) -std=c++20 -O1 -g -Wall -Isrc -o $@ tests/t11_convert.cpp src/numa_place.cpp -lnuma

$(B)/vecs_info: tests/vecs_info.cpp src/common.h | $(B)
	$(CXX) -std=c++20 -O2 -Isrc -o $@ tests/vecs_info.cpp

clean:
	rm -rf $(B)
