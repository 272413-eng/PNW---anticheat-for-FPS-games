#!/usr/bin/env bash
set -euo pipefail
# Build the Vulkan-on-D3D12 driver in the dedicated C:-backed WSL distro.
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends build-essential ninja-build pkg-config \
  python3-venv python3-mako python3-yaml python3-ply python3-packaging bison flex \
  libexpat1-dev libzstd-dev zlib1g-dev libdrm-dev libx11-dev libxcb1-dev \
  libxcb-randr0-dev libxcb-present-dev libxcb-xfixes0-dev libxrandr-dev \
  libx11-xcb-dev libxcb-keysyms1-dev libxcb-dri3-dev libxcb-shm0-dev libxcb-sync-dev \
  libxshmfence-dev libwayland-dev wayland-protocols spirv-tools spirv-headers \
  libvulkan-dev libglvnd-dev directx-headers-dev ca-certificates curl xz-utils
mkdir -p /opt/pnw-render/mesa-build
cd /opt/pnw-render/mesa-build
if [[ ! -f mesa-26.0.8.tar.xz ]]; then
  curl --fail --location --max-time 120 https://archive.mesa3d.org/mesa-26.0.8.tar.xz -o mesa-26.0.8.tar.xz
fi
sha256sum mesa-26.0.8.tar.xz > source.sha256
if [[ ! -d mesa-26.0.8 ]]; then tar -xf mesa-26.0.8.tar.xz; fi
if [[ ! -x venv/bin/meson ]]; then
  python3 -m venv venv
  venv/bin/pip install meson==1.9.1 mako pyyaml ply packaging
fi
cd mesa-26.0.8
echo 'PNW_SOURCE_AND_DEPENDENCIES_READY'
if [[ ! -f subprojects/DirectX-Headers-1.0/meson.build ]]; then
  curl --fail --location --max-time 120 \
    https://codeload.github.com/microsoft/DirectX-Headers/tar.gz/refs/tags/v1.618.1 \
    -o ../DirectX-Headers-v1.618.1.tar.gz
  sha256sum ../DirectX-Headers-v1.618.1.tar.gz > ../directx-headers.sha256
  mkdir -p subprojects/DirectX-Headers-1.0
  tar -xf ../DirectX-Headers-v1.618.1.tar.gz -C subprojects/DirectX-Headers-1.0 --strip-components=1
fi
# Wine requests the KHR names of capability-query APIs promoted to Vulkan 1.1.
# Dozen already implements the buffer query; Mesa common code implements the
# semaphore/fence queries (returning no support for unsupported handle types).
# Advertise those query aliases only; do not change reported GPU feature values.
python3 - <<'PY'
from pathlib import Path
p=Path('src/microsoft/vulkan/dzn_device.c')
s=p.read_text()
marker='static const struct vk_instance_extension_table instance_extensions = {'
assert marker in s
if '.KHR_external_memory_capabilities' not in s[:s.index('dzn_physical_device_get_extensions')]:
    s=s.replace(marker,marker+'\n   .KHR_external_memory_capabilities          = true,\n   .KHR_external_semaphore_capabilities       = true,\n   .KHR_external_fence_capabilities           = true,',1)
    p.write_text(s)
PY
../venv/bin/meson setup build --prefix=/opt/pnw-render/mesa-install --libdir=lib \
  --buildtype=release --wrap-mode=nodownload \
  -Dgallium-drivers=[] -Dvulkan-drivers=microsoft-experimental \
  -Dplatforms=x11 -Dglx=disabled -Degl=disabled -Dgbm=disabled \
  -Dopengl=false -Dgles1=disabled -Dgles2=disabled -Dllvm=disabled \
  -Dshared-glapi=disabled -Dglvnd=disabled -Dbuild-tests=false -Dtools=[] \
  -Dvalgrind=disabled -Dlibunwind=disabled -Dvideo-codecs=[]
ninja -C build -j4
../venv/bin/meson install -C build
echo 'PNW_DZN_INSTALLED'
