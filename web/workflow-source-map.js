// Each source names a workflow manifest under web/direct3d-source/.
const workflowSources = {
  "direct3d_low_poly": [
    {
      "id": "direct3d_low_poly",
      "label": "04 · Low Poly"
    }
  ],
  "direct3d_low_vram": [
    {
      "id": "direct3d_low_vram",
      "label": "05 · Low VRAM"
    }
  ],
  "direct3d_max_detail": [
    {
      "id": "direct3d_max_detail",
      "label": "02 · Max Detail"
    }
  ],
  "direct3d_multiview": [
    {
      "id": "direct3d_multiview",
      "label": "03 · Multiview"
    }
  ],
  "hi3d_comfy_1024": [
    {
      "id": "hi3d_comfy_1024_hi3d01",
      "label": "01 · Hi3D geometry"
    },
    {
      "id": "hi3d_comfy_1024_hi3d04",
      "label": "04 · UV and UltraTex"
    }
  ],
  "hi3d_comfy_1536": [
    {
      "id": "hi3d_comfy_1536_hi3d01",
      "label": "01 · Hi3D geometry"
    },
    {
      "id": "hi3d_comfy_1536_hi3d04",
      "label": "04 · UV and UltraTex"
    }
  ],
  "hi3d_comfy_lowpoly_1024": [
    {
      "id": "hi3d_comfy_lowpoly_1024_hi3d01",
      "label": "01 · Hi3D geometry"
    },
    {
      "id": "hi3d_comfy_lowpoly_1024_hi3d04",
      "label": "04 · Low Poly and UltraTex"
    }
  ],
  "game_asset_character_part": [
    {
      "id": "game_asset_character_part_split08",
      "label": "08 · Character part"
    }
  ],
  "game_asset_native": [
    {
      "id": "game_asset_native_character05",
      "label": "05 · Game asset"
    }
  ],
  "high_detail_native": [
    {
      "id": "high_detail_native_gguf",
      "label": "High Quality GGUF"
    },
    {
      "id": "high_detail_native_character05",
      "label": "05 · UltraTex finish"
    }
  ],
  "high_detail_pixal3d_multiview": [
    {
      "id": "high_detail_pixal3d_multiview_pixal",
      "label": "Pixal3D · Multiview geometry"
    },
    {
      "id": "high_detail_pixal3d_multiview_gguf",
      "label": "High Quality GGUF"
    },
    {
      "id": "high_detail_pixal3d_multiview_hi3d04",
      "label": "04 · UltraTex materials"
    }
  ],
  "game_asset_pixal3d_multiview": [
    {
      "id": "game_asset_pixal3d_multiview_pixal",
      "label": "Pixal3D · Multiview geometry"
    },
    {
      "id": "game_asset_pixal3d_multiview_character05",
      "label": "05 · Game mesh and UltraTex"
    }
  ],
  "high_detail_pixal3d_turnaround": [
    {
      "id": "high_detail_pixal3d_turnaround_pixal",
      "label": "Pixal3D · Multiview geometry"
    },
    {
      "id": "high_detail_pixal3d_turnaround_hi3d04",
      "label": "04 · UltraTex materials"
    }
  ]
};

export function sourcesForProfile(key) {
  return Object.hasOwn(workflowSources, key) ? workflowSources[key] : [];
}
