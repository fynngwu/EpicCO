NVCC ?= nvcc
ARCH ?= sm_70
CPU_CXX ?= g++

all: solver

solver: src/solver_gpu.cu src/solver.cpp src/tsp.h
	$(NVCC) -O3 -std=c++17 -arch=$(ARCH) -Xcompiler -O3 -o $@ src/solver_gpu.cu src/solver.cpp -lm

cpu: src/solver.cpp src/tsp.h
	$(CPU_CXX) -O3 -DNDEBUG -std=c++17 -DCPU_ONLY -o solver_cpu src/solver.cpp -lm

clean:
	rm -f solver solver_cpu

.PHONY: all cpu clean
