#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONUTF8=1
export UV_PYTHON_INSTALL_DIR="$ROOT/.tools/python"
export UV_LINK_MODE=copy
export UV_NO_CACHE=1
export UV_MANAGED_PYTHON=1

MANIFEST="$ROOT/installer/manifest.json"

# Platform check
if [[ "$(uname -s)" != "Linux" ]] || [[ "$(uname -m)" != "x86_64" ]]; then
    echo "64-bit Linux (x86_64) is required." >&2
    exit 1
fi

# Options
SKIP_RIG=false
NO_LAUNCH=false
PLAN=false
VERIFY_ONLY=false
ACCEPT_DINOV3_LICENSE=false
WORKSHOP_ONLY=false
RIG_ONLY=false
WITH_HI3D=false
WITH_PIXAL_COMFY=false
WITH_PIXAL_COMFY_HD=false
WITH_DIRECT3D=false
ACCEPT_HI3D_LICENSES=false

usage() {
    echo "  --with-pixal-comfy     Add High Detail · Pixal3D Four-view turnaround using the Hi3D engine."
    echo "  --with-pixal-comfy-hd  Also add the High Detail multiview GGUF refiner."
    echo "  --with-direct3d  Add the four Direct3D V3 profiles using the managed Hi3D engine."
    echo "Usage: $0 [--skip-rig] [--no-launch] [--plan] [--verify-only] [--accept-dinov3-license] [--workshop-only] [--rig-only] [--with-hi3d] [--accept-hi3d-licenses]"
    exit 1
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --skip-rig) SKIP_RIG=true; shift ;;
        --no-launch) NO_LAUNCH=true; shift ;;
        --plan) PLAN=true; shift ;;
        --verify-only) VERIFY_ONLY=true; shift ;;
        --accept-dinov3-license) ACCEPT_DINOV3_LICENSE=true; shift ;;
        --workshop-only) WORKSHOP_ONLY=true; shift ;;
        --rig-only) RIG_ONLY=true; shift ;;
        --with-hi3d) WITH_HI3D=true; shift ;;
        --with-pixal-comfy) WITH_PIXAL_COMFY=true; WITH_HI3D=true; shift ;;
        --with-pixal-comfy-hd) WITH_PIXAL_COMFY_HD=true; WITH_PIXAL_COMFY=true; WITH_HI3D=true; shift ;;
        --with-direct3d) WITH_DIRECT3D=true; WITH_HI3D=true; shift ;;
        --accept-hi3d-licenses) ACCEPT_HI3D_LICENSES=true; shift ;;
        --with-kimodo) echo "Kimodo is not supported on Linux yet." >&2; exit 1 ;;
        *) echo "Unknown option: $1"; usage ;;
    esac
done

if [ "$WITH_HI3D" = true ] && [ "$RIG_ONLY" = true ]; then
    echo "--with-hi3d cannot be combined with --rig-only." >&2
    exit 1
fi
if [ "$ACCEPT_HI3D_LICENSES" = true ] && [ "$WITH_HI3D" = false ]; then
    echo "--accept-hi3d-licenses requires --with-hi3d." >&2
    exit 1
fi

if [ "$PLAN" = true ]; then
    python3 -m json.tool "$MANIFEST"
    exit 0
fi

if [ "$WITH_HI3D" = true ] && [ "$VERIFY_ONLY" = false ] && [ "$ACCEPT_HI3D_LICENSES" = false ]; then
    echo "Experimental Linux Hi3D includes multiple model licences. Read these files:"
    printf '  %s\n' "$ROOT/licenses/Hi3D-1.0-LICENSE.md" "$ROOT/licenses/DINOv3-LICENSE.md" "$ROOT/licenses/FLUX.2-klein-base-9B-LICENSE.md"
    echo "The bundled UltraTex model is non-commercial."
    read -r -p 'After reading the terms, type ACCEPT to install Hi3D: ' ANSWER || ANSWER=""
    if [ "$ANSWER" != ACCEPT ]; then
        echo "Hi3D licences not accepted. No installation performed." >&2
        exit 1
    fi
    ACCEPT_HI3D_LICENSES=true
fi

# Manifest reads
UV_URL=$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d["sources"]["uv_linux"]["url"])' "$MANIFEST" "$MANIFEST")
UV_SHA=$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d["sources"]["uv_linux"]["sha256"])' "$MANIFEST" "$MANIFEST")

# UV Installation
UV="$ROOT/.tools/uv/uv"
if [ ! -f "$UV" ]; then
    if [ "$VERIFY_ONLY" = true ]; then
        echo "uv is not installed. Run install-studio.sh first." >&2
        exit 1
    fi
    mkdir -p "$ROOT/.tools/uv"
    curl -fL --max-time 180 -o "$ROOT/.tools/uv/uv.tar.gz" "$UV_URL"
    ACTUAL_SHA=$(sha256sum "$ROOT/.tools/uv/uv.tar.gz" | cut -d' ' -f1)
    if [ "$ACTUAL_SHA" != "$UV_SHA" ]; then
        rm "$ROOT/.tools/uv/uv.tar.gz"
        echo "uv checksum mismatch. No downloaded executable was run." >&2
        exit 1
    fi
    tar -xzf "$ROOT/.tools/uv/uv.tar.gz" -C "$ROOT/.tools/uv" --strip-components=1
    chmod +x "$UV"
fi

# Python provisioning
if [ "$VERIFY_ONLY" = true ]; then
    PY="$ROOT/.venv/bin/python"
else
    if ! "$UV" python install 3.11 --no-bin; then
        echo "Python 3.11 provisioning failed." >&2
        exit 1
    fi
    PY=$("$UV" python find 3.11)
    if [ -z "$PY" ]; then
        echo "Python 3.11 was not found." >&2
        exit 1
    fi
fi

# DINOv3 License
if [ "$WORKSHOP_ONLY" = false ] && [ "$RIG_ONLY" = false ] && [ "$VERIFY_ONLY" = false ] && [ "$ACCEPT_DINOV3_LICENSE" = false ]; then
    echo "TRELLIS Studio code: MIT. Model dependencies retain their own terms."
    echo "DINOv3 is governed by licenses/DINOv3-LICENSE.md, including use restrictions."
    echo "Read: https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md"
    cat "$ROOT/licenses/DINOv3-LICENSE.md"
    read -r -p 'After reading it, type ACCEPT to accept the DINOv3 license, or anything else to exit: ' ANSWER || ANSWER=""
    if [ "$ANSWER" != "ACCEPT" ]; then
        echo "No installation performed."
        exit 1
    fi
    ACCEPT_DINOV3_LICENSE=true
fi

# Setup Call
ARGS=("$ROOT/installer/setup.py" "--uv" "$UV")
[ "$ACCEPT_DINOV3_LICENSE" = true ] && ARGS+=("--accept-dinov3-license")
[ "$SKIP_RIG" = true ] && ARGS+=("--skip-rig")
[ "$VERIFY_ONLY" = true ] && ARGS+=("--verify-only")
[ "$WORKSHOP_ONLY" = true ] && ARGS+=("--workshop-only")
[ "$RIG_ONLY" = true ] && ARGS+=("--rig-only")

if ! "$PY" "${ARGS[@]}"; then
    echo "Installation did not complete. Fix the reported prerequisite and run the same command again." >&2
    exit 1
fi

if [ "$WITH_HI3D" = true ]; then
    HI3D_PY="$ROOT/.venv/bin/python"
    BLENDER="$(cd "$ROOT" && "$HI3D_PY" -B -c 'from studio_import import find_blender; print(find_blender() or "")')"
    HI3D_ARGS=("$ROOT/installer/install_comfy_hi3d.py")
    [ "$VERIFY_ONLY" = true ] && HI3D_ARGS+=("--verify-only")
    [ "$ACCEPT_HI3D_LICENSES" = true ] && HI3D_ARGS+=("--accept-model-licenses")
    [ -n "$BLENDER" ] && HI3D_ARGS+=("--blender" "$BLENDER")
    if ! "$HI3D_PY" "${HI3D_ARGS[@]}"; then
        echo "Hi3D installation or verification failed. Existing Studio data was left in place." >&2
        exit 1
    fi
fi

if [ "$WITH_DIRECT3D" = true ]; then
    DIRECT3D_ARGS=("$ROOT/installer/install_direct3d.py" --root "$ROOT")
    if [ "$VERIFY_ONLY" = true ]; then
        DIRECT3D_ARGS+=(--verify-only)
    elif [ "$ACCEPT_HI3D_LICENSES" = true ]; then
        # The Hi3D agreement prompt names both DINOv3 and the FLUX base model.
        DIRECT3D_ARGS+=(--accept-model-terms)
    fi
    "$ROOT/.venv/bin/python" -I -B "${DIRECT3D_ARGS[@]}"
fi

if [ "$WITH_PIXAL_COMFY" = true ]; then
    PIXAL_ARGS=("$ROOT/installer/install_pixal_comfy_linux.py" "--root" "$ROOT")
    [ "$WITH_PIXAL_COMFY_HD" = true ] && PIXAL_ARGS+=("--hd")
    [ "$VERIFY_ONLY" = true ] && PIXAL_ARGS+=("--verify-only")
    [ "$ACCEPT_HI3D_LICENSES" = true ] && PIXAL_ARGS+=("--accept-model-licenses")
    "$ROOT/.venv/bin/python" -I -B "${PIXAL_ARGS[@]}"
fi

# Launch
if [ "$NO_LAUNCH" = false ] && [ "$VERIFY_ONLY" = false ]; then
    exec "$ROOT/start-studio.sh"
fi
