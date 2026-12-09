// Minimal CPU+GPU probe used to validate the heterogeneous resource modes.
// It reports the CPU affinity size, the OpenMP thread count the pool injected,
// and the CUDA device it can see, then keeps a small kernel busy briefly so
// that nvidia-smi sampling in the pool records real utilisation.
#include <cstdio>
#include <cstdlib>
#include <chrono>
#include <sched.h>
#include <cuda_runtime.h>
#include <omp.h>

__global__ void burn(float *x, int n, int iters) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    float v = x[i];
    for (int k = 0; k < iters; ++k) v = v * 1.0000001f + 0.0000001f;
    x[i] = v;
}

int main(int argc, char **argv) {
    int seconds = argc > 1 ? atoi(argv[1]) : 2;
    int dev = -1;
    cudaGetDevice(&dev);
    cudaDeviceProp p{};
    cudaGetDeviceProperties(&p, dev);
    int threads = 0;
#pragma omp parallel
    {
#pragma omp atomic
        threads++;
    }
    cpu_set_t set;
    CPU_ZERO(&set);
    sched_getaffinity(0, sizeof(set), &set);
    printf("affinity_cpus=%d omp_threads=%d device=%d name=%s\n",
           CPU_COUNT(&set), threads, dev, p.name);
    fflush(stdout);

    const int n = 1 << 20;
    float *x = nullptr;
    cudaMalloc(&x, n * sizeof(float));
    cudaMemset(x, 0, n * sizeof(float));
    cudaEvent_t a, b;
    cudaEventCreate(&a);
    cudaEventCreate(&b);
    cudaEventRecord(a);
    auto start = std::chrono::steady_clock::now();
    int launches = 0;
    while (std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count() < seconds) {
        for (int k = 0; k < 8; ++k) burn<<<n / 256, 256>>>(x, n, 2000);
        cudaDeviceSynchronize();
        launches += 8;
    }
    cudaEventRecord(b);
    cudaEventSynchronize(b);
    float ms = 0;
    cudaEventElapsedTime(&ms, a, b);
    printf("kernel_ms=%.1f launches=%d\n", ms, launches);
    cudaFree(x);
    return 0;
}
