FROM ubuntu:24.04

RUN apt update && apt install -y \
    git cmake build-essential \
    ffmpeg \
    curl \
    libvulkan1 libvulkan-dev glslc spirv-headers spirv-tools \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# GGML_VULKAN=ON baut den Vulkan-Backend-Check ein (Strix Halo: RADV).
# Default seit 22.12.2026: large-v3 auf der iGPU — gemessen RTF 0.21 (GPU)
# vs 4.54 (CPU), echte Sätze RTF ~0.16. CPU-Opt-out: WHISPER_VULKAN=0.
# Vulkan-Backend braucht spirv-headers/spirv-tools im Build (waren gefehlt —
# der Opt-in war bis dahin nicht einmal baubar).
ARG GGML_VULKAN=ON
RUN git clone https://github.com/ggml-org/whisper.cpp.git . \
    && cmake -B build -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=${GGML_VULKAN} \
    && cmake --build build -j$(nproc)

RUN mkdir /models

EXPOSE 8080

CMD ["sleep", "infinity"]
