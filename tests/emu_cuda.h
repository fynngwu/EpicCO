// Minimal single-thread CUDA emulation, enough to run the device functions of
// solver_gpu.cu on the CPU for correctness testing.  With blockDim.x == 1 there
// is one logical thread per block, so __syncthreads() is a no-op and the
// shared-memory reductions are trivially correct.
#pragma once
#include <cmath>
#include <cstdint>

struct float2 { float x, y; };
static inline float2 make_float2(float x, float y) { return float2{x, y}; }
struct EmuDim { unsigned int x, y, z; };
inline EmuDim blockDim{1, 1, 1};
inline EmuDim threadIdx{0, 0, 0};
inline EmuDim blockIdx{0, 0, 0};

#define __global__
#define __device__
#define __shared__ static
#define __syncthreads() ((void)0)
