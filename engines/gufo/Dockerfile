# syntax=docker/dockerfile:1
#
# Gufo from source (pinned ref) on ROCm 10.1.0 — reproducible container path
# for hosts where the GHCR runtime image is too old for the model you need
# (Qwen4/qwen4exp requires a gufo build >= 1f7792b). Native/systemd install:
# see install/install.sh. Quickstart image (may lag releases): compose.yaml.
#
#   docker build -t gufo-local --build-arg GUFO_REF=1f7792b engines/gufo/
#
#   docker run --rm --device /dev/kfd --device /dev/dri \
#     --group-add video --ipc=host --ulimit memlock=-1 \
#     -v "$MODELS_ROOT/gguf:/models:ro" -v gufo-models:/root/.local/share/gufo \
#     -p 8080:8080 gufo-local \
#     serve --host 0.0.0.0 --port 8080 llm \
#       --model /models/chat/large/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
#
# STATUS: first build compiles the full tree against the ROCm base — expect
# 30–60 min and a ~10 GB base pull; not yet validated end-to-end on this repo.
# Canonical fast path stays `nix build` in a gufo checkout → ./result/bin/gufo
# (pinned GCC 16.2 + ROCm 10.1.0 toolchain, see gufo docs/install.md).

ARG ROCM_IMAGE=rocm/dev-ubuntu-24.04:10.1.0-full

FROM ${ROCM_IMAGE} AS builder
ARG GUFO_REPO=https://github.com/gufo-org/gufo.git
ARG GUFO_REF=main
ENV DEBIAN_FRONTEND=noninteractive
# Build deps per gufo docs/install.md "Build from source" — ROCm itself ships
# in the base image (hipBLAS/Lt, rocBLAS, hipCUB, rocPRIM, rocWMMA).
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git cmake ninja-build pkg-config \
      libicu-dev libssl-dev libwebp-dev libopus-dev \
      libavformat-dev libavcodec-dev libavutil-dev libswscale-dev ffmpeg \
    && rm -rf /var/lib/apt/lists/*
# Rust >= 1.88 for the extension PNG/audio codecs (Ubuntu's rustc is too old).
ENV RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
      | sh -s -- -y --default-toolchain 1.88.0 --profile minimal
ENV PATH="/opt/cargo/bin:${PATH}"
RUN git clone "${GUFO_REPO}" /src && git -C /src checkout "${GUFO_REF}"
WORKDIR /src
# GUFO_EXTENSIONS_FROM_LOCK=ON: only the official extensions, as releases do.
RUN cmake --preset release -DCMAKE_INSTALL_PREFIX=/opt/gufo \
        -DGUFO_EXTENSIONS_FROM_LOCK=ON \
    && cmake --build --preset release --parallel "$(nproc)" \
    && cmake --install build/release

FROM ${ROCM_IMAGE} AS runtime
ENV DEBIAN_FRONTEND=noninteractive
# Same shared-lib set as the builder — the -dev packages pull the runtime
# libs, which keeps this stage correct without guessing soname versions.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl \
      libicu-dev libssl-dev libwebp-dev libopus-dev \
      libavformat-dev libavcodec-dev libavutil-dev libswscale-dev ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=builder /opt/gufo /opt/gufo
ENV PATH=/opt/gufo/bin:${PATH}
# Extension/model store (gufo model install, gufo extension install):
VOLUME /root/.local/share/gufo
WORKDIR /models
EXPOSE 8080
ENTRYPOINT ["gufo"]
# Inside a container gufo must listen on 0.0.0.0 or the published port stays dead.
CMD ["serve", "--host", "0.0.0.0", "--port", "8080", "llm", "--model", "/models/model.gguf"]