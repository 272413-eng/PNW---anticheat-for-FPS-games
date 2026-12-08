FROM ubuntu:24.04@sha256:9c7f200c07e3d4a03e7249d2c16bf66a51120fb876aa2242cf31451412543289
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates python3 ffmpeg mesa-utils vulkan-tools libvulkan1 \
    libgl1 libegl1 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/pnw
COPY pnw/__init__.py pnw/demo_header.py pnw/demo_framing.py /opt/pnw/pnw/
COPY docker/headless/preflight.py /opt/pnw/preflight.py
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/pnw
ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics,video,display,compat32
ENTRYPOINT ["python3", "/opt/pnw/preflight.py"]
CMD ["--mode", "gpu", "--output", "/reports/gpu.json"]
