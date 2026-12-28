# HMVB50 (Hermes Music Video B50)

a [Hermes Agent](https://github.com/NousResearch/hermes-agent) skill that makes a whole music video on one 16 GB
Intel Arc Pro B50. song, singer, sets, lip-sync, final cut. one card, all local.



https://github.com/user-attachments/assets/23c5c6e8-9d22-40f1-95e5-aac5e7e0a91a



## MB50UA: Make B50 Useful Again

in my homelab this is filed as an MB50UA project. we're always chasing more vram, and it's easy to look at a 16 GB
card and think it can't do the fun stuff anymore. this is the reminder that it can. the mighty B50 does a lot if
you pick the right models, use the quantized builds, run one thing at a time and let the agent do the boring
parts.

this is the exact setup i use. the skill, the driver script, the ComfyUI workflows and the one custom node are all
in here, so you can do the same thing on your own B50 (or any XPU/GPU that runs these models in ComfyUI).

## How it works

the skill runs a music video end to end:

1. **Song**: YuE2 writes and sings it (or bring your own audio).
2. **Treatment**: the agent writes a concept and picks 2-3 sets (locations).
3. **Plates**: Qwen-Image 2.1 renders the singer and one empty plate per set. You approve a contact sheet. An
   optional second character gets their own plate (the 3-reference shot variants use it), and a wardrobe/look change
   on an approved singer is an identity-preserving Qwen-Image-Edit on the plate, never a re-roll.
4. **Shots**: MiniMax-H3 lip-syncs the singer to the song (or InfiniteTalk for exact framing), and renders the
   non-singing scene shots.
5. **Cut**: Demucs pulls the vocals for lip-sync, and ffmpeg assembles the clips over the original song.

The agent is the director. `mv.py` does the rendering, retries and assembly, and it can resume after a crash.
A ~60 s video is ~10-14 shots and takes roughly 30-60 minutes of GPU time at 832x480.

## What's in here

| Path | What |
|---|---|
| `skill/music-video/SKILL.md` | The skill the agent reads: steps, plan format, rules learned the hard way |
| `skill/music-video/references/` | `seam-repair.md` (audible splice), `plate-shots.md` (subject-less shots built from the set plate), `qwen-image-edit.md` (identity-preserving wardrobe swaps), `tts-dialogue-clips.md` (spoken-dialogue clips) |
| `skill/music-video/scripts/` | `mv.py` driver (`new`, `timeline`, `check`, `preview`, `start`, `status`, `assemble`), `render_watch.sh` (completion watcher for long renders), `qwen_image_edit.py` (wardrobe-variant renderer) |
| `workflows/` | ComfyUI API-format workflows with `PARAM_*` placeholders that `mv.py` fills in |
| `comfyui-nodes/ComfyUI-DemucsVocals/` | Small custom node: Demucs vocal stem separation (CPU) |

Workflows:

| Workflow | Model | Used for |
|---|---|---|
| `mv_character` | Qwen-Image 2.1 | singer reference image and the empty set plates |
| `mv_vocals` | Demucs htdemucs | vocals stem (lip-sync follows the voice, not the drums) |
| `mv_sing_mm` | MiniMax-H3 ref-to-video + turbo LoRA | lip-sync shot, song anchored at frame 0 |
| `mv_perform` | MiniMax-H3 ref-to-video + turbo LoRA | scene shot, no lip-sync |
| `mv_sing_mm3` / `mv_perform3` | MiniMax-H3 ref-to-video + turbo LoRA + third reference | the same two shots with an optional second character (`<Picture 3>`) |
| `mv_keyframe2` | Qwen-Image 2.1 (two references) | exact first frame for InfiniteTalk shots |
| `mv_sing_it` | Wan 2.1 i2v 480p + InfiniteTalk + lightx2v LoRA | lip-sync shot from that first frame |
| `yue2_song` | YuE2 3B | song from style tags + lyrics (optional) |

## Requirements

> **Full setup: [docs/comfyui-setup.md](docs/comfyui-setup.md).** It covers the exact image build, package versions,
> runtime flags, quants and sampler settings that every number here was measured on. The big ones:
> ComfyUI runs with **`--disable-dynamic-vram`** (the Intel image turns DynamicVRAM on by default), with
> `OMNI_COMFYUI_RESERVE_VRAM_GB=1` instead of 4, 64 GB of host RAM, and int8 ConvRot / NVFP4 model builds.

**ComfyUI on XPU.** I run Intel's [llm-scaler](https://github.com/intel/llm-scaler) omni image, built for `bmg` at commit `ef201d2` (ComfyUI 0.43.0, torch 2.14 XPU).
Every node except two is in ComfyUI core (MiniMax-H3, Qwen-Image 2.1, YuE2, InfiniteTalk, audio trim, switch
nodes). The extra nodes are:

- [ComfyUI-VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) (`VHS_VideoCombine`)
- `comfyui-nodes/ComfyUI-DemucsVocals` from this repo: copy it into `custom_nodes/`,
  `pip install -r requirements.txt`, then restart ComfyUI. If it is missing, `mv.py` uses the full mix.

**Models.** The file names are below, relative to ComfyUI's `models/` folders. All of them are on Hugging Face
(Comfy-Org repackaged repos or the model authors' repos). If your files have other names, edit the loader nodes in the
workflow JSONs.

| Folder | File |
|---|---|
| `diffusion_models/` | `Qwen/qwen_image_2.1_int8_convrot.safetensors` |
| `text_encoders/` | `qwen3vl_8b_int8_convrot.safetensors` |
| `vae/` | `Qwen/qwen_image_2.1_vae_bf16.safetensors` |
| `diffusion_models/` | `MiniMaxH3/minimax_h3_ref2va_pruned_int8_convrot.safetensors` |
| `text_encoders/` | `MiniMaxH3/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` |
| `vae/` | `MiniMaxH3/minimax_h3_video_vae_int8_convrot.safetensors`, `MiniMaxH3/minimax_h3_audio_vae_fp32.safetensors` |
| `loras/` | `MiniMaxH3/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors` |
| `diffusion_models/` | `WAN/wan2.1_i2v_480p_14B_fp8_scaled.safetensors` (InfiniteTalk only) |
| `loras/` | `WAN/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` (InfiniteTalk only) |
| `model_patches/` | `wan2.1_infiniteTalk_single_fp16.safetensors` (InfiniteTalk only) |
| `text_encoders/` | `WAN2.2/umt5_xxl_fp8_e4m3fn_scaled.safetensors` (InfiniteTalk only) |
| `vae/` | `WAN2.2/wan_2.1_vae.safetensors` (InfiniteTalk only) |
| `audio_encoders/` | `wav2vec2-chinese-base_fp16.safetensors` (InfiniteTalk only) |
| `diffusion_models/` | `Qwen/qwen_image_edit_2509_fp8_e4m3fn.safetensors` (wardrobe variants only) |
| `text_encoders/` | `qwen/qwen_2.5_vl_7b_fp8_scaled.safetensors` (wardrobe variants only) |
| `vae/` | `Qwen/qwen_image_vae.safetensors` (wardrobe variants only; 16ch - never the 2.1 VAE) |
| `checkpoints/` | `YUE2/yue2_3b_int8_convrot.safetensors` (song generation only) |

Demucs downloads its own weights on first use.

**Agent side.** Python 3.10+ with ffmpeg and ffprobe on the PATH. `mv.py` uses only the standard library.
For `mv.py timeline` (finds where the vocals are) you also need an OpenAI-compatible speech-to-text server,
for example faster-whisper-server or speaches. Without one, skip `timeline` and place the shots by ear.

## Install

```bash
# skill
cp -r skill/music-video ~/.hermes/skills/            # or wherever your Hermes skills live
# workflows
mkdir -p ~/.hermes/comfyui-workflows && cp workflows/*.json ~/.hermes/comfyui-workflows/
```

Environment for the agent:

| Variable | Required | Meaning |
|---|---|---|
| `COMFYUI_URL` | yes | ComfyUI API as the agent reaches it, e.g. `http://comfyui:8188` |
| `COMFYUI_PUBLIC_URL` | yes | the same ComfyUI as your browser reaches it; used for the preview and final video links |
| `COMFY_MCP_WORKFLOW_DIR` | no | folder with the workflow JSONs (default `/opt/data/comfyui-workflows`) |
| `MV_STT_URL` | for `timeline` | speech-to-text base URL; the driver POSTs to `/v1/audio/transcriptions` |
| `MV_STT_MODEL` | no | model name sent to the STT server (default `whisper-1`) |
| `MV_STT_API_KEY` | no | bearer token for the STT server |

`SKILL.md` uses Hermes' in-container paths (`/opt/data/...`). Change them if your layout is different.

## Using it

Ask the agent for a music video ("make a music video for this song", or "write a 60 s synthwave song about
night driving and make a video for it"). It writes `plan.json`, runs `mv.py check`, and sends you a preview
sheet of the singer and the sets. Nothing long renders until you approve. Then it runs `mv.py start` in the
background and gives you a link when `final.mp4` is ready.

By hand:

```bash
mv.py new  runs/neon-rain song.mp3   # run dir + plan.json template
mv.py timeline runs/neon-rain        # 4 s Whisper windows -> timeline.json
$EDITOR runs/neon-rain/plan.json     # treatment, sets, shots (see SKILL.md)
mv.py check runs/neon-rain           # validates, prints the shot list and an ETA
mv.py preview runs/neon-rain         # singer + set plates only
mv.py start runs/neon-rain           # full render, detached
mv.py status runs/neon-rain
```

## B50 notes

- Speed: Qwen-Image 2.1 ~50 s per image. MiniMax-H3 (4-step turbo) ~1.5 s per frame at 832x480, so a 5 s shot
  takes ~3 min. InfiniteTalk is about 2x slower per second of video. Demucs runs on CPU in ~15 s.
- 832x480 is the default. 1024x576 also fits (~2x slower per frame). To use it, change `width`/`height` in the
  four MiniMax shot JSONs (`mv_sing_mm`, `mv_perform`, `mv_sing_mm3`, `mv_perform3`) and the `W, H` constants in
  `mv.py` together. 1344x768 does not fit
  in 16 GB: ComfyUI offloads most of the model and the speed falls a lot.
- Wan 2.2 S2V was tested and dropped (weak lip-sync at a usable step count). LTX-2 adds hard cuts inside one clip.
- Memory mode: DynamicVRAM **off** (`--disable-dynamic-vram`). If you leave the image default (on), expect different
  speeds and fit. Check the ComfyUI log for `Dynamic vram disabled with argument`.
- Everything runs one job at a time on one GPU. Other ComfyUI jobs queue in front of the renders.

### MiniMax H3 resolution and Turbo quality

The bundled workflows and timings above use **832×480 and 4-step Turbo**. The following are contributor
observations on a B50, not changes to those defaults.

- **Render closer to H3's native canvas.** Both **704×1248 portrait** and **1248×704 landscape** ran on the B50 and
  looked substantially better than earlier smaller renders. Both dimensions are multiples of 32 and sit below H3's
  [roughly 1 MP target](https://docs.comfy.org/tutorials/video/minimax/minimax-h3) (768×1344 portrait or 1344×768
  landscape). These were production comparisons, not a controlled test separating pixel count, framing, and distance
  from the target canvas. Check wall time, offload and host RAM on a representative shot; a successful render does not
  mean it fits entirely in VRAM or works at every clip length.
- **8-step Turbo v1.1 was the practical choice.** It looked better than 4-step in an earlier lower-resolution test.
  A 20-step base run did show cleaner stubble and skin there, but it also framed the face closer. At **704×1248**,
  a 20-step run without Turbo showed no worthwhile improvement over 8-step on the material tested. To try it, use
  `MiniMaxH3/minimax_h3_ref2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors` at strength `1`, with **8** scheduler
  steps, `res_multistep` and `simple`, in a copy of the graph. Change the adapter and step count together.
- **Judge native output before upscaling.** The contributor preferred the overall look of the near-native 8-step renders
  and stopped using SeedVR2 as a routine pass. Budget roughly **1.6× the 4-step render time** as a local estimate, not a
  guaranteed ratio or a benchmark that includes upscaling. Keep SeedVR2 for targeted restoration or a larger required
  delivery size.

For a continuous shot that needs more than one render, see [H3 shot chaining](skill/music-video/references/h3-shot-chaining.md)
for the optional Motion Context workflow and source-audio lock.

## License

MIT, see `LICENSE`. This covers the code and docs in this repo only. The models have their own licenses.
Check each model card before you use the output.
