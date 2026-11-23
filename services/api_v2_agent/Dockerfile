# ── Stage 1: build llama-cpp-python with OpenBLAS ─────────────────────
FROM public.ecr.aws/lambda/python:3.12 AS builder

RUN dnf install -y \
        cmake \
        gcc-c++ \
        make \
        openblas-devel \
        git \
    && dnf clean all

# GGML_NATIVE=OFF: by default llama.cpp compiles for the build machine's CPU (here a GitHub runner), and
# Lambda's CPUs may lack those instructions: the image then dies at init (Runtime.ExitError). Target the
# x86 features every Lambda CPU has instead.
ENV CMAKE_ARGS="-DGGML_BLAS=ON -DGGML_BLAS_VENDOR=OpenBLAS -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON"
RUN pip install --no-cache-dir llama-cpp-python>=0.3.0


# ── Stage 2: runtime image ────────────────────────────────────────────
FROM public.ecr.aws/lambda/python:3.12

RUN dnf install -y \
        openblas-devel \
        libgomp \
        libgfortran \
        libquadmath \
    && dnf clean all

ENV LD_LIBRARY_PATH=/usr/lib64:$LD_LIBRARY_PATH

COPY --from=builder /var/lang/lib/python3.12/site-packages/llama_cpp \
                    /var/lang/lib/python3.12/site-packages/llama_cpp
COPY --from=builder /var/lang/lib/python3.12/site-packages/llama_cpp_python-*.dist-info \
                    /var/lang/lib/python3.12/site-packages/

COPY libs/transit_core/ ${LAMBDA_TASK_ROOT}/libs/transit_core/
COPY requirements-dev.txt ${LAMBDA_TASK_ROOT}/requirements-dev.txt
RUN grep -v 'llama-cpp-python' ${LAMBDA_TASK_ROOT}/requirements-dev.txt \
      > /tmp/runtime-reqs.txt || true; \
    if [ -s /tmp/runtime-reqs.txt ]; then \
        cd ${LAMBDA_TASK_ROOT} && pip install --no-cache-dir -r /tmp/runtime-reqs.txt; \
    fi

RUN pip install --no-cache-dir diskcache numpy jinja2 typing-extensions

COPY libs/ ${LAMBDA_TASK_ROOT}/libs/
COPY contracts/ ${LAMBDA_TASK_ROOT}/contracts/

COPY services/api_v2_agent/__init__.py  ${LAMBDA_TASK_ROOT}/api_v2_agent/__init__.py
COPY services/api_v2_agent/v2_main.py   ${LAMBDA_TASK_ROOT}/api_v2_agent/v2_main.py
COPY services/api_v2_agent/agent.py     ${LAMBDA_TASK_ROOT}/api_v2_agent/agent.py

COPY services/api_v2_agent/Qwen3-0.6B-Q4_K_M.gguf \
     ${LAMBDA_TASK_ROOT}/model.gguf

LABEL com.amazonaws.lambda.feature.snapstart="Allow"

CMD ["api_v2_agent.v2_main.handler"]