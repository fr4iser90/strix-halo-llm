FROM ubuntu:24.04

RUN apt update && apt install -y \
    git cmake build-essential \
    ffmpeg \
    curl \
    libvulkan1 libvulkan-dev glslc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# GGML_VULKAN=ON baut den Vulkan-Backend-Check ein (Strix Halo: RADV);
# Combined mit WHISPER_DEVICE=Vulkan + /dev/dri-Passthrough läuft large-v3
# dann auf der iGPU statt auf der CPU (~3-8× schneller, opt-in — Default CPU).
ARG GGML_VULKAN=OFF
RUN git clone https://github.com/ggml-org/whisper.cpp.git . \
    && cmake -B build -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=${GGML_VULKAN} \
    && cmake --build build -j$(nproc)

RUN mkdir /models

EXPOSE 8080

CMD ["sleep", "infinity"]
