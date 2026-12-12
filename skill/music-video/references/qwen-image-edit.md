# Qwen-Image-Edit: character-plate appearance variants

Use when a re-cut must keep the approved singer's identity but change her appearance (wardrobe swap,
hair/color change). mv.py's mv_character is pure t2i: a new seed is a new face. This is the sanctioned
ad-hoc exception for asset prep only; the edited plate enters the pipeline as `plan.character.image` and all shot
rendering stays in mv.py. Runner: `scripts/qwen_image_edit.py` (verified defaults baked in).

## Reference-box facts (llm-scaler omni image)

- ComfyUI runs in a container (the llm-scaler omni image documented in `docs/comfyui-setup.md`); if it runs on
  your host, `docker exec` is the fastest probe path: `docker exec -i <container> python3 - < probe.py` runs a
  probe script without copying files.
- ComfyUI app `/llm/ComfyUI`; models `/llm/ComfyUI/models/{diffusion_models,vae,clip,loras}`; server input dir
  `/data/input` (where uploads land); output `/data/output`.
- HTTP API = `$COMFYUI_URL`; the public media URL (`COMFYUI_PUBLIC_URL`) serves only - uploads 405 there.

## Verified pairing (edit models take 16-channel latents)

| Slot | Value | Why |
|---|---|---|
| UNETLoader | `Qwen/qwen_image_edit_2509_fp8_e4m3fn.safetensors`, weight_dtype `default` | `img_in.weight [3072, 64]` = 16ch x 2x2 patch |
| CLIPLoader | `qwen/qwen_2.5_vl_7b_fp8_scaled.safetensors`, type `qwen_image`, device `default` | the edit model card's own workflow uses it |
| VAELoader | `Qwen/qwen_image_vae.safetensors` | 16ch (4D convs) |

Never pair an edit model with `qwen_image_2.1_vae_bf16`: it is a 64ch video VAE (5D convs) and the job dies at
sampling with "The size of tensor a (64) must match the size of tensor b (16)". The 2.1 VAE belongs to the
mv_character t2i path only. (Other edit-model variants exist, e.g. 2511 bf16/fp8; 2509 fp8 is the proven one.)

Timing on B50: ~280-305 s per 20-step plate at ~1 MP; the first job pays the model load. `/free`
(unload_models + free_memory) first when `/queue` is empty. Three variants ~= 15 min, cheap enough to offer
the user a choice.

## Graph skeleton (API format; validated end-to-end)

Wiring copied from the canonical workflow the model file embeds in its metadata (below); settings match it:

```
UNETLoader -> ModelSamplingAuraFlow(shift 3) -> CFGNorm(strength 1) -> KSampler
LoadImage -> ImageScaleToTotalPixels(lanczos, megapixels 1.0, resolution_steps 1)
    -> VAEEncode(vae)                                -> KSampler.latent_image (denoise 1.0)
    -> TextEncodeQwenImageEditPlus(clip, prompt, vae, image1=scaled) -> KSampler.positive
    -> second EditPlus, empty prompt                              -> KSampler.negative
KSampler(steps 20, cfg 2.5, euler, simple) -> VAEDecode -> SaveImage
```

- KSampler API inputs are by name: seed, steps, cfg, sampler_name, scheduler, denoise, model, positive,
  negative, latent_image.
- If a build lacks EditPlus, `TextEncodeQwenImageEdit` takes `image` (single ref) instead of `image1`.
- Advanced inputs can be mandatory at the API even when the UI workflow hides them: ImageScaleToTotalPixels
  requires `resolution_steps` (default 1) or /prompt answers 400 `required_input_missing`.
- cfg 2.5 still needs a negative slot; the canonical graph feeds it an empty-prompt EditPlus.

Settings reference (the model card's own note, embedded in the file metadata):

| Model | Steps | CFG |
|---|---|---|
| Official bf16 | 50 | 4.0 |
| fp8_e4m3fn | 20 | 2.5 |
| fp8 + Lightning 4steps LoRA | 4 | 1.0 |

## Prompt template (identity held; three garment swaps came back clean)

```
Keep this exact woman: same face, same expression with lips slightly parted, same hair,
same frontal pose and framing, same soft even studio lighting, same plain neutral gray background.
Change only her clothing: <one concrete garment clause: fabric, fit, coverage>.
```

One variant per submission; vary only the clause. Vision-QA each result: change landed, face/hair/expression/
background unchanged, no shoulder/neck/collar deformation. Slightly soft knit texture is normal at 20 steps.

## Getting wiring you can trust (instead of guessing)

1. Safetensors `__metadata__` can embed the canonical ComfyUI UI workflow (parse: 8-byte LE header length +
   JSON; keys `workflow` and sometimes `prompt`). Node `widgets_values` + `links` give exact model names, node
   set and sampler values. Check any ComfyUI-sourced model file's metadata before hand-building.
2. Latent-channel check from headers: transformer `img_in.weight [out, latent_ch*patch^2]` vs VAE
   `decoder.conv_in.weight` channel count. Mismatched pairing fails at sampling, not at validation.
3. `/object_info/<Node>` nests the spec under `input` (singular) with `required`/`optional`. The plural `inputs`
   key is workflow-graph JSON format; parsing object_info with it silently yields `{}`.
4. Always read /prompt 400 bodies: `node_errors` names the exact node and missing field.

## Variant run dir (reuse the approved cut)

Goal: same video, new appearance. Rooms, audio and edit stay identical to the approved version; only shots
re-render.

1. `mkdir /opt/data/music-videos/<slug>-<variant>`; copy `song.mp3`, `timeline.json`, `plan.json` from the
   original run. In the plan change only `character.image` -> the chosen variant's path (also update
   `character.prompt` text so the plan stays self-documenting; it is unused while `image` is set).
2. Copy the original `sets/*.png` into `<new>/sets/`: preview_sheet reads local files.
3. Seed `<new>/state.json` `done` with the original run's ComfyUI filenames for each `set_<name>`, `vocals`,
   `vocals_offset`, `song`. HEAD-check each first (`/view?filename=..&subfolder=..&type=input` -> 200); if one is
   gone, re-upload the local copy under a new name. Do NOT seed `character` (mv.py copies `character.image`) or
   any shot id (all shots re-render).
4. `mv.py check` -> ETA is shots only. The preview gate now costs seconds (character is a copy, plates are
   cached): still run it, then `mv.py start`.