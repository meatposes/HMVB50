# ComfyUI setup (exact stack the numbers were measured on)

All timings in this repo come from this setup. If you change a piece of it (memory mode, quant, image version),
your speeds and what fits in 16 GB can differ.

## Hardware

| Part | What |
|---|---|
| GPU | Intel Arc Pro B50, 16 GB (Battlemage, `bmg`), one card |
| Host RAM | 64 GB. The container is capped at 64 GB, with 16 GB shm |
| Other | The host also has an iGPU. That's why `ZE_AFFINITY_MASK=0` is set, to pin ComfyUI to the Arc card |

## Image

Intel's [llm-scaler](https://github.com/intel/llm-scaler) omni ComfyUI image, built from source for `bmg`:

```bash
git clone https://github.com/intel/llm-scaler && cd llm-scaler
git checkout ef201d20b42087fa05cddfb4f3503675bdb1efd6   # "[Omni] Upgrade ComfyUI to 0.43.0 with Kitchen 0.2.40 and AIMDO 0.6.0 (#783)"
cd omni && OMNI_IMAGE_REPOSITORY=llm-scaler-omni XPU_TARGET=bmg bash build.sh
```

That produces `llm-scaler-omni:0.2.0-b3-comfyui-bmg`. What's inside:

| Layer | Package / version | What it does |
|---|---|---|
| Base | `intel/omix:0.4.1-devel-ubuntu24.04`, oneAPI 2026.1 runtime, oneDNN 2026.0.0 | toolchain + runtime |
| PyTorch | torch 2.14.0+xpu, torchvision 0.29.0+xpu, torchaudio 2.11.0+xpu, triton-xpu 3.8.0 | XPU torch |
| Native kernels | `omni_xpu_kernel` 0.2.0b3+torch214.bmg | XPU kernels (CUTE attention etc.), `OMNI_XPU_REQUIRE_CUTE=1` |
| Operator dispatch | `comfy-kitchen` + `comfy-kitchen-xpu-runtime` 0.2.40 ([xiangyuT/comfy-kitchen-xpu](https://github.com/xiangyuT/comfy-kitchen-xpu) @ `3a5728c`) | INT8/QTensor ops, FP8 QDQ, SVDQuant, AdaLN, RoPE, ConvRot, safe eager fallback |
| Memory allocator | `comfy-aimdo` + `comfy-aimdo-xpu-runtime` 0.6.0 ([xiangyuT/comfy-aimdo-xpu](https://github.com/xiangyuT/comfy-aimdo-xpu) @ `0f86ae8`) | DynamicVRAM weight streaming / XPU allocator. **Not active in our setup**, see below |
| ComfyUI adapter | ComfyUI-OmniXPU (bundled) | attention routing, norms, FP8 bridge, Qwen-Image 2.1 cache, LoRA memory budgets |
| ComfyUI | 0.43.0 (`426f5ee`), frontend 1.57.4, Manager 4.2.2 | MiniMax-H3, Qwen-Image 2.1, YuE2 and InfiniteTalk nodes are all core |

Optional: we run a small overlay on top with two OmniXPU attention-routing patches (Qwen-Image 2.1 cross-attention
and batched D128 self-attention go to the CUTE kernel instead of falling back). They make Qwen-Image a few seconds
faster per image. They are on the `meat` branch of [meatposes/llm-scaler](https://github.com/meatposes/llm-scaler).
Everything here also works on the stock image.

## Runtime config

These are the settings that matter. Everything else is the image default.

| Setting | Value | Why |
|---|---|---|
| ComfyUI arg | **`--disable-dynamic-vram`** | Every number in this repo was measured with DynamicVRAM **off**. The image turns it on by default (`start_comfyui.sh` adds `--enable-dynamic-vram` and the AIMDO `native_hook` allocator unless you pass the disable flag). With it off, ComfyUI uses its classic loader: `NORMAL_VRAM`, and it offloads whole models to system RAM when they don't fit. |
| `OMNI_COMFYUI_RESERVE_VRAM_GB` | `1` | Intel's default is 4. That leaves 4 of the 16 GB unused, and on a B50 you want those GB |
| `ZE_AFFINITY_MASK` | `0` | the Arc card's Level Zero index (the iGPU is the other device) |
| `ZES_ENABLE_SYSMAN` | `1` | lets ComfyUI/torch read memory and temperature |
| `OMNI_XPU_REQUIRE_CUTE` | `1` (image default) | fail loudly instead of silently using slow attention |
| `OMNIXPU_INTERPOLATE_FIX` | `0` (image default) | legacy fix, off |
| shm | 16 GB | video frames go through shared memory |
| Memory limit | 64 GB | text encoders and offloaded weights live in RAM |

Minimal compose (adjust the paths):

```yaml
services:
  comfyui:
    image: llm-scaler-omni:0.2.0-b3-comfyui-bmg
    privileged: true
    devices: ["/dev/dri:/dev/dri"]
    ports: ["8188:8188"]
    shm_size: "16g"
    environment:
      - ZES_ENABLE_SYSMAN=1
      - ZE_AFFINITY_MASK=0
      - OMNI_COMFYUI_RESERVE_VRAM_GB=1
    command: /llm/entrypoints/start_comfyui.sh --disable-dynamic-vram
    volumes:
      - ./models:/llm/ComfyUI/models
      - ./input:/llm/ComfyUI/input
      - ./output:/llm/ComfyUI/output
      - ./custom_nodes:/llm/ComfyUI/custom_nodes
      - ./user:/data/user
      - comfy-cache:/root/.cache          # Demucs + HF downloads
    deploy:
      resources:
        limits:
          memory: 64G
volumes:
  comfy-cache:
```

To check the memory mode after start, look in the ComfyUI log for `Dynamic vram disabled with argument` and
`Set vram state to: NORMAL_VRAM`.

## Custom nodes

| Node pack | Needed for |
|---|---|
| [ComfyUI-VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) | `VHS_VideoCombine` in every video workflow |
| `comfyui-nodes/ComfyUI-DemucsVocals` (this repo) | `mv_vocals`. Copy it into `custom_nodes/` and install `demucs==4.1.0` in the image venv. Restart ComfyUI |

Nothing else. `ComfyUI-XPUShortKVAttention` was only needed for Wan S2V, which this pipeline no longer uses.

## Models and settings, per workflow

### Plates and keyframes: Qwen-Image 2.1 (`mv_character`, `mv_keyframe2`)

| Component | File | Quant |
|---|---|---|
| DiT | `diffusion_models/Qwen/qwen_image_2.1_int8_convrot.safetensors` | int8 ConvRot |
| Text encoder | `text_encoders/qwen3vl_8b_int8_convrot.safetensors` | Qwen3-VL 8B, int8 ConvRot |
| VAE | `vae/Qwen/qwen_image_2.1_vae_bf16.safetensors` | bf16 |
| Cache node | `QwenImage21Cache` | dtype int8, device gpu |

Sampler: KSampler, 25 steps, cfg 1.0, euler / simple. Singer 832x1216, set plates 832x480. ~50 s per image.
`mv_keyframe2` feeds the singer and the set plate as `<image1>` / `<image2>` references through `TextEncodeQwenImage21`.

### Lip-sync and scene shots: MiniMax-H3 (`mv_sing_mm`, `mv_perform`)

| Component | File | Quant |
|---|---|---|
| DiT | `diffusion_models/MiniMaxH3/minimax_h3_ref2va_pruned_int8_convrot.safetensors` | int8 ConvRot, pruned |
| Turbo LoRA | `loras/MiniMaxH3/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors` | bf16, strength 1.0 |
| Text encoder | `text_encoders/MiniMaxH3/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | Qwen3-VL 32B, NVFP4 AWQ |
| Video VAE | `vae/MiniMaxH3/minimax_h3_video_vae_int8_convrot.safetensors` | int8 ConvRot |
| Audio VAE | `vae/MiniMaxH3/minimax_h3_audio_vae_fp32.safetensors` | fp32 |

Sampler: `SamplerCustomAdvanced`, res_multistep / simple, **4 steps** (the workflow has a switch: on = turbo LoRA + 4
steps, off = base model + 20 steps). `MiniMaxH3ReferenceToVideo` 832x480, `ref_image_size: match`, length on the
17k+5 grid (73 = 3 s, 124 = 5.2 s, 243 = 10.1 s at 24 fps). For lip-sync, `MiniMaxH3AddGuide` anchors the trimmed
vocals at frame 0. ~1.5 s per frame.

### Lip-sync from an exact frame: InfiniteTalk (`mv_sing_it`)

| Component | File | Quant |
|---|---|---|
| DiT | `diffusion_models/WAN/wan2.1_i2v_480p_14B_fp8_scaled.safetensors` | fp8 scaled, compute bf16 (`ModelComputeDtype`) |
| Distill LoRA | `loras/WAN/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` | bf16, strength 1.0 |
| InfiniteTalk patch | `model_patches/wan2.1_infiniteTalk_single_fp16.safetensors` | fp16 |
| Text encoder | `text_encoders/WAN2.2/umt5_xxl_fp8_e4m3fn_scaled.safetensors` | fp8 e4m3 |
| VAE | `vae/WAN2.2/wan_2.1_vae.safetensors` | |
| Audio encoder | `audio_encoders/wav2vec2-chinese-base_fp16.safetensors` | fp16 |

Sampler: euler / normal, 4 steps, `CFGGuider` cfg 1.0. `WanInfiniteTalkToVideo` single_speaker, 832x480, 9 motion
frames, audio_scale 1.0, 25 fps, length 4k+1. ~4 min per 3 s.

### Vocals: Demucs (`mv_vocals`)

`htdemucs`, vocals stem, fp32 on **CPU** (so the GPU stays free). The weights download on first run into
`/root/.cache`. ~15 s per 50 s of song.

### Song: YuE2 (`yue2_song`, optional)

| Component | File | Quant |
|---|---|---|
| Checkpoint | `checkpoints/YUE2/yue2_3b_int8_convrot.safetensors` | int8 ConvRot |

ABC stage: temperature 0.7, top_p 0.9, top_k 30, repetition penalty 1.005, 8192 max tokens. Music stage: temperature
1.0, top_p 0.95, top_k 100, repetition penalty 1.2, max 240 s. Then KSampler 32 steps, dpm_2 / sgm_uniform.

### Wardrobe variants (optional): Qwen-Image-Edit (`scripts/qwen_image_edit.py`)

| Component | File | Quant |
|---|---|---|
| DiT | `diffusion_models/Qwen/qwen_image_edit_2509_fp8_e4m3fn.safetensors` | fp8 e4m3fn |
| Text encoder | `text_encoders/qwen/qwen_2.5_vl_7b_fp8_scaled.safetensors` (CLIPLoader type `qwen_image`) | fp8 scaled |
| VAE | `vae/Qwen/qwen_image_vae.safetensors` | 16ch - NEVER the 2.1 VAE (64ch, dies at sampling) |

KSampler 20 steps / cfg 2.5 / euler / simple, denoise 1.0, behind `ModelSamplingAuraFlow` (shift 3) + `CFGNorm`
(1). ~280-305 s per plate at ~1 MP. Used only for identity-preserving wardrobe/look swaps on an approved singer
plate; all shot rendering stays in mv.py. See `skill/music-video/references/qwen-image-edit.md`. The 3-reference
shot variants (`mv_sing_mm3`, `mv_perform3`) reuse the MiniMax-H3 models above; no extra weights.

## Where to get the models

All the files above are on Hugging Face, either in the Comfy-Org repackaged repos or in the model authors' repos.
Keep the subfolder names
(`MiniMaxH3/`, `Qwen/`, `WAN/`, `WAN2.2/`, `YUE2/`) or edit the loader nodes in the workflow JSONs to match.

## Things we tried that didn't make the cut on a B50

- 1344x768 MiniMax-H3: doesn't fit. Most of the model goes to lowvram offload and the speed falls far more than the
  pixel count would suggest. 1024x576 fits and is about 2x slower per frame than 832x480.
- Wan 2.2 S2V: weak lip-sync at 4 steps, and 20 steps took ~20 min per shot. It also needs an XPU SDPA short-key
  workaround or the clips come out black.
- LTX-2: fast, but it puts hard cuts inside a single clip.
- MiniMax-H3 image-to-video (8 steps): sharpest, but extra people show up late in the clip.
