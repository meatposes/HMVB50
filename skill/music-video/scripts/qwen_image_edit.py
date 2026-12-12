#!/usr/bin/env python3
"""Character-plate appearance-variant renderer (Qwen-Image-Edit) for the music-video skill.

Identity-preserving wardrobe/look swaps on an approved singer plate. This is asset prep ONLY: the edited
plate is handed to mv.py as plan.character.image; all shot rendering stays in mv.py. The graph wiring below
is the canonical Qwen-Image-Edit workflow (copied from the workflow embedded in the model's own safetensors
metadata) and was validated end-to-end on the B50. Do not change the VAE: edit models take 16ch latents and
qwen_image_vae is the 16ch VAE; qwen_image_2.1_vae is 64ch and dies at sampling with a tensor-size mismatch.

usage:
  python3 qwen_image_edit.py \
    --src mv/<run>/character.png \
    --base "Keep this exact woman: same face, same expression, same hair, same frontal pose and framing, same soft even studio lighting, same plain neutral gray background. Change only her clothing: " \
    --garment "she wears an oversized light-gray cable-knit sweater." \
    --garment "she wears a fitted black turtleneck." \
    --outdir /opt/data/music-videos/<run>/variants \
    --prefix mv/<run>/variants

--src is either a ComfyUI input-dir name (used as-is) or a local path (uploaded first). Repeat --garment for
each variant; one variant is submitted per call. Prints the saved path per variant and a final summary.
"""
import argparse
import json
import os
import random
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

COMFY = os.environ.get("COMFYUI_URL", "").rstrip("/")
if not COMFY:
    sys.exit("set COMFYUI_URL (the ComfyUI API base, e.g. http://your-comfyui-host:8188)")
# Verified pairing (see references/qwen-image-edit.md). Edit models take 16ch latents.
UNET = "Qwen/qwen_image_edit_2509_fp8_e4m3fn.safetensors"
CLIP = "qwen/qwen_2.5_vl_7b_fp8_scaled.safetensors"
CLIP_TYPE = "qwen_image"
VAE = "Qwen/qwen_image_vae.safetensors"  # 16ch. NEVER qwen_image_2.1_vae (64ch) with edit models.
STEPS = 20
CFG = 2.5
AURA_SHIFT = 3.0
MEGAPIXELS = 1.0


def call(path, payload=None, timeout=120):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(COMFY + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read()
        return json.loads(b) if b else None
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        print(f"!! HTTP {e.code} on {path}:\n{body[:2000]}", flush=True)
        raise


def has(name):
    try:
        return bool(call(f"/object_info/{name}"))
    except Exception:
        return False


def plate_exists(sub, name):
    q = urllib.parse.urlencode({"filename": name, "subfolder": sub, "type": "input"})
    try:
        req = urllib.request.Request(COMFY + "/view?" + q, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except Exception:
        return False


def upload(local, name):
    sub, fname = name.rsplit("/", 1)
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in (("subfolder", sub), ("type", "input"), ("overwrite", "true")):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{fname}"\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n'.encode() + Path(local).read_bytes() + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(COMFY + "/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        res = json.loads(r.read())
    return f"{res['subfolder']}/{res['name']}" if res.get("subfolder") else res["name"]


def resolve_src(src, run_name):
    """src is a ComfyUI input name (contains '/') or a local path (upload it)."""
    if "/" in src and not Path(src).exists():
        sub, _, name = src.rpartition("/")
        if plate_exists(sub, name):
            return src
        # not found under that subfolder; try as a bare name in input root is not possible, so error out
        raise SystemExit(f"source plate not in ComfyUI input dir: {src}")
    # local path: upload under mv/<run_name>/
    local = Path(src)
    if not local.exists():
        raise SystemExit(f"local source not found: {src}")
    up = f"mv/{run_name}/edit_src_{local.name}"
    print(f"uploading local source -> {up}", flush=True)
    return upload(local, up)


def build_graph(src, prompt, prefix, seed, plus, aura, cfgn, scale):
    g = {}
    g["1"] = {"class_type": "UNETLoader", "inputs": {"unet_name": UNET, "weight_dtype": "default"}}
    g["2"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": CLIP, "type": CLIP_TYPE, "device": "default"}}
    g["3"] = {"class_type": "VAELoader", "inputs": {"vae_name": VAE}}
    g["4"] = {"class_type": "LoadImage", "inputs": {"image": src}}
    img_src = ["4", 0]
    if scale:
        g["5"] = {"class_type": "ImageScaleToTotalPixels",
                  "inputs": {"image": ["4", 0], "upscale_method": "lanczos", "megapixels": MEGAPIXELS,
                             "resolution_steps": 1}}
        img_src = ["5", 0]
    g["6"] = {"class_type": "VAEEncode", "inputs": {"pixels": img_src, "vae": ["3", 0]}}
    enc = "TextEncodeQwenImageEditPlus" if plus else "TextEncodeQwenImageEdit"
    ikey = "image1" if plus else "image"
    g["7"] = {"class_type": enc, "inputs": {"clip": ["2", 0], "prompt": prompt, "vae": ["3", 0], ikey: img_src}}
    g["8"] = {"class_type": enc, "inputs": {"clip": ["2", 0], "prompt": "", "vae": ["3", 0], ikey: img_src}}
    model_src, nid = ["1", 0], 9
    if aura:
        g[str(nid)] = {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": model_src, "shift": AURA_SHIFT}}
        model_src, nid = [str(nid), 0], nid + 1
    if cfgn:
        g[str(nid)] = {"class_type": "CFGNorm", "inputs": {"model": model_src, "strength": 1.0}}
        model_src, nid = [str(nid), 0], nid + 1
    g[str(nid)] = {"class_type": "KSampler", "inputs": {
        "seed": seed, "steps": STEPS, "cfg": CFG, "sampler_name": "euler", "scheduler": "simple",
        "denoise": 1.0, "model": model_src, "positive": ["7", 0], "negative": ["8", 0], "latent_image": ["6", 0]}}
    ks, dec, sio = str(nid), str(nid + 1), str(nid + 2)
    g[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": ["3", 0]}}
    g[sio] = {"class_type": "SaveImage", "inputs": {"images": [dec, 0], "filename_prefix": prefix}}
    return g


def run_graph(g, label, dest):
    r = call("/prompt", {"prompt": g, "client_id": "hermes-mv"})
    if r.get("node_errors"):
        print(f"[{label}] NODE ERRORS: {json.dumps(r['node_errors'])[:1200]}", flush=True)
        return False
    pid = r["prompt_id"]
    t0 = time.time()
    print(f"[{label}] submitted {pid}", flush=True)
    while True:
        time.sleep(4)
        h = call(f"/history/{pid}")
        if pid in h and h[pid].get("status", {}).get("completed") is not None:
            break
        if time.time() - t0 > 900:
            call("/interrupt", {})
            print(f"[{label}] TIMEOUT", flush=True)
            return False
    st = h[pid]["status"]
    if st.get("status_str") != "success":
        msgs = [m[1].get("exception_message", "") for m in st.get("messages", []) if m[0] == "execution_error"]
        print(f"[{label}] FAILED ({time.time()-t0:.0f}s): {' '.join(msgs)[:800]}", flush=True)
        return False
    files = [f for o in h[pid]["outputs"].values() for f in (o.get("images") or [])
             if isinstance(f, dict) and f.get("filename")]
    if not files:
        print(f"[{label}] no outputs", flush=True)
        return False
    q = urllib.parse.urlencode({"filename": files[0]["filename"], "subfolder": files[0].get("subfolder", ""),
                                "type": files[0].get("type", "output")})
    with urllib.request.urlopen(COMFY + "/view?" + q, timeout=300) as rr, open(dest, "wb") as fh:
        shutil.copyfileobj(rr, fh)
    print(f"[{label}] ok in {time.time()-t0:.0f}s -> {dest} ({dest.stat().st_size} bytes)", flush=True)
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True, help="ComfyUI input name (mv/<run>/character.png) or local path")
    ap.add_argument("--base", required=True, help="preservation prefix prompt")
    ap.add_argument("--garment", action="append", required=True, help="one change clause; repeat per variant")
    ap.add_argument("--outdir", required=True, help="local dir for downloaded variants")
    ap.add_argument("--prefix", default=None, help="SaveImage prefix (default mv/<run>/variants)")
    ap.add_argument("--run-name", default=None, help="run slug for uploads/defaults (default derived from outdir)")
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    run_name = args.run_name or outdir.name
    prefix = args.prefix or f"mv/{run_name}/variants"

    plus, aura, cfgn, scale = (has("TextEncodeQwenImageEditPlus"), has("ModelSamplingAuraFlow"),
                               has("CFGNorm"), has("ImageScaleToTotalPixels"))
    print(f"node support: EditPlus={plus} AuraFlow={aura} CFGNorm={cfgn} ScaleToPixels={scale}", flush=True)

    src = resolve_src(args.src, run_name)
    print(f"source plate: {src}", flush=True)

    # free model memory only when the queue is idle
    try:
        q = call("/queue")
        n = len(q.get("queue_running") or []) + len(q.get("queue_pending") or [])
        if n == 0:
            call("/free", {"unload_models": True, "free_memory": True})
            print("queue empty; freed model memory", flush=True)
        else:
            print(f"queue busy ({n}); not freeing", flush=True)
    except Exception as e:
        print("queue check failed:", e, flush=True)

    ok = 0
    for i, garment in enumerate(args.garment):
        label = f"variant{i}"
        prompt = (args.base.rstrip() + " " + garment.strip()).strip()
        dest = outdir / f"{run_name}_variant{i}.png"
        g = build_graph(src, prompt, prefix, random.randrange(2 ** 31), plus, aura, cfgn, scale)
        if run_graph(g, label, dest):
            ok += 1
    print(f"done: {ok}/{len(args.garment)} variants -> {outdir}", flush=True)
    sys.exit(0 if ok == len(args.garment) else 5)


if __name__ == "__main__":
    main()
