# ComfyUI auf gfx1151 (Strix Halo) mit Qwen-Image-2.1-Support.
#
# Basis: torch 2.9.1+ROCm 7.2 (LlamaWare) mit vor-geclonem ComfyUI.
# Qwen-Image-2.1 Support kam 2026-09-19 in den ComfyUI-Core (PR #16400,
# Support ab >= 0.37) — das Basis-Image ist älter, daher Checkout auf v0.49.0.
# torch/torchvision bleiben unangetastet (ungepinnt in requirements.txt,
# Assert unten erzwingt ROCm-Torch).
#
# check-comfyui.sh (aus dem Basis-Image) kopiert /opt/ComfyUI-pre-cloned beim
# Container-Start nach /opt/ComfyUI — deshalb hier nur pre-cloned aktualisieren.
ARG COMFY_BASE=ignatberesnev/comfyui-gfx1151:v0.2
FROM ${COMFY_BASE}

ARG COMFY_VERSION=v0.49.0

RUN git -C /opt/ComfyUI-pre-cloned remote get-url origin \
 && git -C /opt/ComfyUI-pre-cloned fetch --tags --force origin \
 && git -C /opt/ComfyUI-pre-cloned checkout -f "${COMFY_VERSION}" \
 && /opt/venv/bin/pip install --no-cache-dir -r /opt/ComfyUI-pre-cloned/requirements.txt \
 && /opt/venv/bin/python -c "import torch; assert 'rocm' in torch.__version__, 'torch wurde ersetzt: ' + torch.__version__; print('torch OK (ROCm erhalten):', torch.__version__)"