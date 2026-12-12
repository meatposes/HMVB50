#!/usr/bin/env python3
"""Music-video pipeline driver for Hermes Agent (ComfyUI on one Intel Arc Pro B50).

    mv.py new <run_dir> <song.mp3>     create run_dir, copy the song, write plan.json template
    mv.py timeline <run_dir> [step]    find where the vocals are (Whisper per window), writes timeline.json
    mv.py check <run_dir>              validate plan.json, print the shot timeline and an ETA
    mv.py preview <run_dir>            render only the character + set plates (detached, ~1 min each) and
                                       a contact sheet for the user to approve before the full render
    mv.py start <run_dir>              render + assemble in the background (detached; safe to poll)
    mv.py status <run_dir>             progress, ETA, errors, final file
    mv.py assemble <run_dir>           (re)build final.mp4 from rendered clips
    mv.py work <run_dir>               foreground worker (what `start` runs)

All renders go through ComfyUI workflows in COMFY_MCP_WORKFLOW_DIR: mv_character (singer + set plates),
mv_vocals (Demucs), mv_sing_mm (MiniMax-H3 lip-sync), mv_keyframe2 + mv_sing_it (InfiniteTalk lip-sync),
mv_perform (MiniMax-H3 scene shots). Shots whose prompt names <Picture 3> use the 3-reference variants
mv_sing_mm3 / mv_perform3 (a second character reference, plan key "character2"). Everything is resumable:
finished steps are skipped on restart.
"""
import json
import math
import os
import random
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.dont_write_bytecode = True

def _req_env(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise SystemExit(f"missing required env var {name} (see the repo README: COMFYUI_URL is the ComfyUI API, "
                         f"e.g. http://comfyui:8188; COMFYUI_PUBLIC_URL is the address your browser uses for it)")
    return v.rstrip("/")

COMFY = _req_env("COMFYUI_URL")
PUBLIC = _req_env("COMFYUI_PUBLIC_URL")
WF_DIR = Path(os.environ.get("COMFY_MCP_WORKFLOW_DIR", "/opt/data/comfyui-workflows"))
# Speech-to-text for `mv.py timeline`: any OpenAI-compatible /v1/audio/transcriptions endpoint
# (faster-whisper-server, speaches, LocalAI, OpenArc, the OpenAI API ...). Optional: only `timeline` uses it.
STT_URL = os.environ.get("MV_STT_URL", "").rstrip("/")
STT_MODEL = os.environ.get("MV_STT_MODEL", "whisper-1")
STT_KEY = os.environ.get("MV_STT_API_KEY", "")
W, H, FPS = 832, 480, 24
IT_FPS = 25                # InfiniteTalk renders at 25 fps
LIPSYNC = ("minimax", "infinitetalk")
DUR = {"perform": (2.0, 10.0), "minimax": (1.5, 10.0), "infinitetalk": (1.0, 3.2)}
ETA = {"image": 50, "vocals": 30, "swap": 60}

PLAN_TEMPLATE = {
    "title": "Song title",
    "song": "song.mp3",
    "song_start": 0.0,
    "song_end": None,
    "lipsync": "minimax",
    "treatment": "One paragraph: concept, story beat per section, look (palette, light, lens).",
    "style": "cinematic, shallow depth of field, rich color grade",
    "character": {
        "prompt": "Front-facing medium shot of ONE young woman singer, <hair>, <distinctive outfit>, "
                  "neutral background, soft even studio light, sharp face, photo",
        "image": None,
    },
    "sets": {
        "rooftop": "Empty rain-wet rooftop at night, low railing, glowing city skyline, purple sky, no people",
    },
    "shots": [
        {"type": "perform", "set": "rooftop", "dur": 5.0,
         "prompt": "The woman from <Picture 1> walks across the rooftop from <Picture 2> toward the camera, slow dolly back"},
        {"type": "sing", "set": "rooftop", "dur": 4.0,
         "prompt": "The woman from <Picture 1> stands at the railing of the rooftop from <Picture 2>, medium close-up, "
                   "she sings the song with clear lip movements, slow push-in"},
    ],
}


# ---------- small helpers ----------

def engine(plan, s):
    """Render engine of a shot: 'perform', 'minimax' or 'infinitetalk'."""
    return "perform" if s["type"] == "perform" else plan.get("lipsync", "minimax")


def mm_frames(dur):
    """MiniMax-H3 length on its 17k+5 grid, covering dur at 24 fps."""
    return 17 * max(1, math.ceil((dur * FPS - 5) / 17)) + 5


def it_frames(dur):
    """InfiniteTalk length (4k+1) covering dur at 25 fps."""
    return 4 * math.ceil((dur * IT_FPS - 1) / 4) + 1


def shot_eta(plan, s):
    e = engine(plan, s)
    if e == "infinitetalk":
        return ETA["image"] + 60 + 2.2 * it_frames(float(s["dur"]))
    return 30 + 1.35 * mm_frames(float(s["dur"]))


def has_node(name):
    try:
        return bool(call(f"/object_info/{name}"))
    except Exception:
        return False


def log(run, msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(run / "log.txt", "a") as f:
        f.write(line + "\n")


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except FileNotFoundError:
        return default


def jsave(p, obj):
    tmp = Path(str(p) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(p)


def call(path, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(COMFY + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return json.loads(body) if body else None


def upload(local, name):
    """Upload a file into ComfyUI's input dir as mv/<run>/<file>; returns the LoadImage/LoadAudio name."""
    sub, fname = name.rsplit("/", 1)
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in (("subfolder", sub), ("type", "input"), ("overwrite", "true")):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{fname}"\r\n'
                 f"Content-Type: application/octet-stream\r\n\r\n".encode() + Path(local).read_bytes() + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(COMFY + "/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        res = json.loads(r.read())
    return f"{res['subfolder']}/{res['name']}" if res.get("subfolder") else res["name"]


def download(fileinfo, dest):
    q = urllib.parse.urlencode({"filename": fileinfo["filename"], "subfolder": fileinfo.get("subfolder", ""),
                                "type": fileinfo.get("type", "output")})
    with urllib.request.urlopen(f"{COMFY}/view?{q}", timeout=300) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    if Path(dest).stat().st_size == 0:
        raise RuntimeError(f"empty download {fileinfo}")


def fill(wid, params):
    """Load a workflow and substitute PARAM_ placeholders with native types."""
    g = json.loads((WF_DIR / f"{wid}.json").read_text())
    for node in g.values():
        for k, v in list(node["inputs"].items()):
            if isinstance(v, str) and v.startswith("PARAM_"):
                name = v[6:]
                if name.startswith(("INT_", "FLOAT_", "STR_", "BOOL_")):
                    kind, name = name.split("_", 1)
                else:
                    kind = "STR"
                key = name.lower()
                if key not in params:
                    raise KeyError(f"{wid}: missing param {key}")
                val = params[key]
                node["inputs"][k] = int(val) if kind == "INT" else float(val) if kind == "FLOAT" else val
    return g


def run_workflow(run, wid, params, timeout=1800):
    """Submit, wait, return list of output file infos (videos first)."""
    r = call("/prompt", {"prompt": fill(wid, params), "client_id": "hermes-mv"})
    if r.get("node_errors"):
        raise RuntimeError(f"{wid} rejected: {json.dumps(r['node_errors'])[:500]}")
    pid, t0 = r["prompt_id"], time.time()
    while True:
        time.sleep(4)
        h = call(f"/history/{pid}")
        if pid in h and h[pid].get("status", {}).get("completed") is not None:
            break
        if time.time() - t0 > timeout:
            call("/interrupt", {})
            raise RuntimeError(f"{wid} timed out after {timeout}s")
    st = h[pid]["status"]
    if st.get("status_str") != "success":
        msgs = [m[1].get("exception_message", "") for m in st["messages"] if m[0] == "execution_error"]
        raise RuntimeError(f"{wid} failed: {' '.join(msgs)[:500]}")
    files = []
    for out in h[pid]["outputs"].values():
        for kind in ("gifs", "videos", "images"):
            for f in out.get(kind, []) or []:
                if isinstance(f, dict) and f.get("filename"):
                    files.append(dict(f, kind=kind))
    files.sort(key=lambda f: (f["kind"] == "images", "-audio" not in f["filename"]))
    log(run, f"  {wid} done in {time.time() - t0:.0f}s")
    return files


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def mean_luma(path):
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf",
                          "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stdout
    vals = [float(x.split("=")[1]) for x in out.splitlines() if "YAVG" in x]
    return sum(vals) / len(vals) if vals else 0.0


# ---------- plan ----------

def load_plan(run):
    plan = jload(run / "plan.json")
    if plan is None:
        raise SystemExit(f"no plan.json in {run}")
    song = run / plan["song"] if not Path(plan["song"]).is_absolute() else Path(plan["song"])
    plan["_song"] = song
    end = plan.get("song_end") or duration(song)
    plan["song_end"] = end
    t = float(plan.get("song_start") or 0)
    errors = []
    sets = plan.get("sets") or {}
    if plan.get("lipsync", "minimax") not in LIPSYNC:
        errors.append(f"lipsync must be one of {LIPSYNC}")
    if not 1 <= len(sets) <= 4:
        errors.append("plan needs 1-4 'sets' (name -> prompt of the EMPTY location, no people)")
    for name, p in sets.items():
        if not isinstance(p, str) or not p.strip():
            errors.append(f"set {name}: prompt must be a non-empty string")
    c2 = plan.get("character2")
    if c2 is not None and not (isinstance(c2, dict) and (c2.get("prompt") or c2.get("image"))):
        errors.append("character2: needs a 'prompt' or an 'image'")
    for i, s in enumerate(plan["shots"]):
        s["id"] = f"{i:03d}_{s['type']}"
        s["start"] = round(t, 3)
        d = float(s["dur"])
        if s["type"] not in ("sing", "perform"):
            errors.append(f"shot {i}: type must be 'sing' or 'perform'")
            t += d
            continue
        e = engine(plan, s)
        lo, hi = DUR[e]
        if not lo <= d <= hi:
            errors.append(f"shot {i}: {s['type']} ({e}) dur {d} outside {lo}-{hi}s")
        if s.get("set") not in sets:
            errors.append(f"shot {i}: 'set' must name one of {list(sets)}")
        p = s.get("prompt", "")
        if not p:
            errors.append(f"shot {i}: missing prompt")
        elif e != "infinitetalk" and ("<Picture 1>" not in p or "<Picture 2>" not in p):
            errors.append(f"shot {i}: MiniMax prompt must name the singer as <Picture 1> and the set as <Picture 2>")
        if "<Picture 3>" in p:
            if c2 is None:
                errors.append(f"shot {i}: prompt names <Picture 3> but the plan has no 'character2'")
            elif e == "infinitetalk":
                errors.append(f"shot {i}: <Picture 3> is only supported on the minimax/perform engines")
        t += d
    span = end - float(plan.get("song_start") or 0)
    if abs(t - end) > 0.25:
        errors.append(f"shots cover {t - float(plan.get('song_start') or 0):.2f}s but song span is {span:.2f}s "
                      f"(song_start..song_end); adjust durations")
    return plan, errors


def eta_seconds(plan, state):
    done = state.get("done", {})
    secs = 0
    if not plan["character"].get("image") and "character" not in done:
        secs += ETA["image"]
    c2 = plan.get("character2")
    if c2 and not c2.get("image") and "character2" not in done:
        secs += ETA["image"]
    secs += ETA["image"] * sum(1 for n in plan.get("sets", {}) if f"set_{n}" not in done)
    if "vocals" not in done and any(s["type"] == "sing" for s in plan["shots"]):
        secs += ETA["vocals"]
    secs += sum(shot_eta(plan, s) for s in plan["shots"] if s["id"] not in done)
    return secs + 3 * ETA["swap"]


# ---------- stages ----------

def stage_character(run, plan, state):
    if "character" in state["done"]:
        return state["done"]["character"]
    img = plan["character"].get("image")
    local = run / "character.png"
    if img:
        if Path(img).resolve() != local.resolve():
            shutil.copy(img, local)
    else:
        log(run, "character: generating reference image")
        files = run_workflow(run, "mv_character", {"prompt": plan["character"]["prompt"], "width": 832,
                                                    "height": 1216, "seed": random.randrange(2**31)})
        download(files[0], local)
    name = upload(local, f"mv/{run.name}/character.png")
    state["done"]["character"] = name
    return name


def stage_character2(run, plan, state):
    """Optional second character reference (plan key 'character2'), used as <Picture 3> in shots."""
    c2 = plan.get("character2")
    if not c2:
        return None
    if "character2" in state["done"]:
        return state["done"]["character2"]
    img = c2.get("image")
    local = run / "character2.png"
    if img:
        if Path(img).resolve() != local.resolve():
            shutil.copy(img, local)
    else:
        log(run, "character2: generating reference image")
        files = run_workflow(run, "mv_character", {"prompt": c2["prompt"], "width": 832,
                                                    "height": 1216, "seed": random.randrange(2**31)})
        download(files[0], local)
    name = upload(local, f"mv/{run.name}/character2.png")
    state["done"]["character2"] = name
    jsave(run / "state.json", state)
    return name


def stage_sets(run, plan, state):
    """One empty-location plate per set (Qwen t2i). Shots use it as <Picture 2> / <image2>."""
    for name, prompt in plan["sets"].items():
        key = f"set_{name}"
        if key in state["done"]:
            continue
        log(run, f"set plate {name}")
        p = prompt + (", " + plan["style"] if plan.get("style") else "") + ", empty location, no people"
        files = run_workflow(run, "mv_character", {"prompt": p, "width": W, "height": H, "seed": random.randrange(2**31)})
        local = run / "sets" / f"{name}.png"
        local.parent.mkdir(exist_ok=True)
        download(files[0], local)
        state["done"][key] = upload(local, f"mv/{run.name}/set_{name}.png")
        jsave(run / "state.json", state)


def preview_sheet(run, plan, state):
    """Contact sheet: character + every set plate, labelled. Uploaded so the user can open it."""
    imgs = [("character", run / "character.png")]
    if plan.get("character2") and (run / "character2.png").exists():
        imgs.append(("character2", run / "character2.png"))
    imgs += [(n, run / "sets" / f"{n}.png") for n in plan["sets"]]
    args, chains = [], []
    for i, (label, path) in enumerate(imgs):
        args += ["-i", str(path)]
        chains.append(f"[{i}:v]scale=832:480:force_original_aspect_ratio=decrease,pad=832:520:(ow-iw)/2:0:black,"
                      f"drawtext=text='{label}':fontcolor=white:fontsize=28:x=10:y=488[v{i}]")
    n = len(imgs)
    cols = min(n, 2)
    layout = "|".join(f"{(i % cols) * 832}_{(i // cols) * 520}" for i in range(n))
    fc = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(n)) + (
        f"xstack=inputs={n}:layout={layout}:fill=black[out]" if n > 1 else "copy[out]")
    out = run / "preview.jpg"
    ff(*args, "-filter_complex", fc, "-map", "[out]", "-frames:v", "1", "-q:v", "3", str(out))
    name = upload(out, f"mv/{run.name}/preview.jpg")
    sub, fname = name.rsplit("/", 1)
    state["preview"] = f"{PUBLIC}/view?" + urllib.parse.urlencode({"filename": fname, "subfolder": sub, "type": "input"})
    jsave(run / "state.json", state)
    log(run, f"PREVIEW {state['preview']}")


def stage_vocals(run, plan, state, song_name):
    """Demucs vocals stem of the covered span (lip-sync models follow the voice, not the drums).
    Falls back to the full mix when the ComfyUI-DemucsVocals node is not loaded."""
    if "vocals" in state["done"]:
        return state["done"]["vocals"], state["done"]["vocals_offset"]
    start = max(0.0, float(plan.get("song_start") or 0) - 1.0)
    span = plan["song_end"] - start + 1.0
    if not has_node("DemucsSeparate"):
        log(run, "vocals: DemucsSeparate not loaded in ComfyUI, lip-sync uses the full mix")
        state["done"].update(vocals=song_name, vocals_offset=0.0)
        return song_name, 0.0
    log(run, f"vocals: Demucs on {start:.1f}-{start + span:.1f}s")
    r = call("/prompt", {"prompt": fill("mv_vocals", {"audio": song_name, "start": start, "duration": span}),
                         "client_id": "hermes-mv"})
    pid = r["prompt_id"]
    while True:
        time.sleep(3)
        h = call(f"/history/{pid}")
        if pid in h and h[pid].get("status", {}).get("completed") is not None:
            break
    if h[pid]["status"].get("status_str") != "success":
        raise RuntimeError("mv_vocals failed")
    f = [a for o in h[pid]["outputs"].values() for a in o.get("audio", [])][0]
    local = run / "vocals.flac"
    download(f, local)
    name = upload(local, f"mv/{run.name}/vocals.flac")
    state["done"].update(vocals=name, vocals_offset=start)
    jsave(run / "state.json", state)
    return name, start


def shot_prompt(plan, s):
    return s["prompt"] + (". " + plan["style"] if plan.get("style") else "")


def stage_shots(run, plan, state, ref, ref2, voc, voc_off):
    """Render every shot. Lip-sync shots get the vocals span anchored; black clips are retried once."""
    for s in plan["shots"]:
        if s["id"] in state["done"]:
            continue
        e = engine(plan, s)
        d = float(s["dur"])
        set_img = state["done"][f"set_{s['set']}"]
        use3 = bool(ref2) and "<Picture 3>" in s.get("prompt", "")
        local = run / "clips" / f"{s['id']}.mp4"
        local.parent.mkdir(exist_ok=True)
        if e == "infinitetalk":
            key = f"key_{s['id']}"
            if key not in state["done"]:
                kp = s.get("keyframe") or ("The woman from <image1>, same face, hair and outfit, in the place from "
                                           "<image2>, " + s["prompt"])
                log(run, f"keyframe {s['id']}")
                files = run_workflow(run, "mv_keyframe2", {"prompt": kp + (", " + plan["style"] if plan.get("style") else ""),
                                                           "ref_image": ref, "set_image": set_img, "width": W, "height": H,
                                                           "seed": random.randrange(2**31)})
                kl = run / "keyframes" / f"{s['id']}.png"
                kl.parent.mkdir(exist_ok=True)
                download(files[0], kl)
                state["done"][key] = upload(kl, f"mv/{run.name}/key_{s['id']}.png")
                jsave(run / "state.json", state)
            n = it_frames(d)
            wid, params = "mv_sing_it", {"prompt": shot_prompt(plan, s), "image": state["done"][key], "audio": voc,
                                         "start": s["start"] - voc_off, "duration": n / IT_FPS, "frames": n}
        elif e == "minimax":
            n = mm_frames(d)
            wid = "mv_sing_mm3" if use3 else "mv_sing_mm"
            params = {"prompt": shot_prompt(plan, s), "ref_image": ref, "set_image": set_img,
                      "audio": voc, "start": s["start"] - voc_off, "duration": n / FPS, "frames": n}
            if use3:
                params["character2_image"] = ref2
        else:
            n = mm_frames(d)
            wid = "mv_perform3" if use3 else "mv_perform"
            params = {"prompt": shot_prompt(plan, s), "ref_image": ref, "set_image": set_img, "frames": n}
            if use3:
                params["character2_image"] = ref2
        for attempt in (1, 2):
            log(run, f"{e} {s['id']} ({d}s, {n} frames, attempt {attempt})")
            files = run_workflow(run, wid, dict(params, seed=random.randrange(2**31)))
            download(files[0], local)
            luma = mean_luma(local)
            if luma > 18:
                break
            log(run, f"  black output (luma {luma:.1f}), retrying with a new seed")
        else:
            raise RuntimeError(f"{s['id']}: black output twice ({wid})")
        state["done"][s["id"]] = str(local)
        jsave(run / "state.json", state)


def assemble(run, plan=None, state=None):
    if plan is None:
        plan, _ = load_plan(run)
    state = state or jload(run / "state.json", {"done": {}})
    seg_dir = run / "segments"
    seg_dir.mkdir(exist_ok=True)
    listing = []
    for s in plan["shots"]:
        clip = state["done"].get(s["id"])
        seg = seg_dir / f"{s['id']}.mp4"
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},format=yuv420p"
        if clip and Path(clip).exists():
            ff("-i", clip, "-t", f"{s['dur']:.3f}", "-vf", vf + f",tpad=stop_mode=clone:stop_duration={s['dur']}",
               "-t", f"{s['dur']:.3f}", "-an", "-c:v", "libx264", "-crf", "18", "-preset", "fast", str(seg))
        else:  # missing clip: hold the keyframe or character still so timing stays intact
            still = run / "keyframes" / f"{s['id']}.png"
            still = still if still.exists() else run / "sets" / f"{s.get('set')}.png"
            still = still if still.exists() else run / "character.png"
            ff("-loop", "1", "-i", str(still), "-t", f"{s['dur']:.3f}", "-vf", vf, "-an",
               "-c:v", "libx264", "-crf", "18", "-preset", "fast", str(seg))
            log(run, f"assemble: {s['id']} has no clip, used a still")
        listing.append(f"file '{seg}'")
    (run / "segments.txt").write_text("\n".join(listing) + "\n")
    start = float(plan.get("song_start") or 0)
    total = sum(float(s["dur"]) for s in plan["shots"])
    final = run / "final.mp4"
    ff("-f", "concat", "-safe", "0", "-i", str(run / "segments.txt"), "-ss", f"{start}", "-t", f"{total:.3f}",
       "-i", str(plan["_song"]), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
       "-shortest", "-movflags", "+faststart", str(final))
    name = upload(final, f"mv/{run.name}/{run.name}.mp4")
    sub, fname = name.rsplit("/", 1)
    url = f"{PUBLIC}/view?" + urllib.parse.urlencode({"filename": fname, "subfolder": sub, "type": "input"})
    state["final"] = {"path": str(final), "url": url, "duration": round(duration(final), 2)}
    jsave(run / "state.json", state)
    log(run, f"FINAL {final} ({state['final']['duration']}s) {url}")
    return state["final"]


def work(run, preview_only=False):
    plan, errors = load_plan(run)
    if errors:
        raise SystemExit("plan errors:\n  " + "\n  ".join(errors))
    state = jload(run / "state.json", {}) or {}
    state.setdefault("done", {})
    state.update(stage="starting", error=None, pid=os.getpid(), started=state.get("started") or time.time())
    jsave(run / "state.json", state)
    try:
        state["stage"] = "character"
        jsave(run / "state.json", state)
        ref = stage_character(run, plan, state)
        ref2 = stage_character2(run, plan, state)
        song_name = state["done"].get("song") or upload(plan["_song"], f"mv/{run.name}/song{plan['_song'].suffix}")
        state["done"]["song"] = song_name
        state["stage"] = "sets"
        jsave(run / "state.json", state)
        stage_sets(run, plan, state)
        if preview_only:
            preview_sheet(run, plan, state)
            state["stage"] = "preview ready"
            return
        state["stage"] = "vocals"
        jsave(run / "state.json", state)
        voc, voc_off = stage_vocals(run, plan, state, song_name)
        state["stage"], state["eta_s"] = "shots", round(eta_seconds(plan, state))
        jsave(run / "state.json", state)
        call("/free", {"unload_models": True, "free_memory": True})
        stage_shots(run, plan, state, ref, ref2, voc, voc_off)
        state["stage"] = "assemble"
        jsave(run / "state.json", state)
        assemble(run, plan, state)
        state["stage"] = "done"
    except Exception as e:  # recorded for `status`; rerun `start` to resume
        state["stage"], state["error"] = "failed", f"{type(e).__name__}: {e}"
        log(run, f"ERROR {state['error']}")
        raise
    finally:
        state["pid"] = None
        state["finished"] = time.time()
        jsave(run / "state.json", state)


# ---------- commands ----------

def cmd_new(run, song):
    run.mkdir(parents=True, exist_ok=True)
    dst = run / ("song" + Path(song).suffix)
    shutil.copy(song, dst)
    if not (run / "plan.json").exists():
        tpl = dict(PLAN_TEMPLATE, song=dst.name)
        jsave(run / "plan.json", tpl)
    print(f"run dir {run}\nsong {dst} ({duration(dst):.1f}s)\nnext: mv.py timeline {run}; then write plan.json; mv.py check {run}")


def transcribe(wav):
    """POST one WAV to the OpenAI-compatible transcription endpoint, return the text."""
    boundary = uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{STT_MODEL}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{Path(wav).name}"\r\n'
            f"Content-Type: audio/wav\r\n\r\n").encode() + Path(wav).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if STT_KEY:
        headers["Authorization"] = f"Bearer {STT_KEY}"
    req = urllib.request.Request(STT_URL + "/v1/audio/transcriptions", data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=120) as r:
        return (json.loads(r.read()).get("text") or "").strip()


def cmd_timeline(run, step=4.0):
    if not STT_URL:
        raise SystemExit("set MV_STT_URL to an OpenAI-compatible speech-to-text server (e.g. http://whisper:8000); "
                         "or skip `timeline` and place the shots by ear")
    plan = jload(run / "plan.json", {})
    song = run / plan.get("song", "song.mp3")
    total = duration(song)
    tmp = run / "tmp_stt"
    tmp.mkdir(exist_ok=True)
    rows = []
    t = 0.0
    while t < total:
        wav = tmp / f"{t:07.2f}.wav"
        ff("-ss", f"{t}", "-t", f"{step}", "-i", str(song), "-ac", "1", "-ar", "16000", str(wav))
        try:
            words = transcribe(wav)
        except Exception as e:  # one bad window should not kill the timeline
            print(f"  STT failed for {t:.1f}s: {e}", file=sys.stderr)
            words = ""
        rows.append({"start": round(t, 2), "end": round(min(t + step, total), 2), "words": words})
        print(f"{t:6.1f}-{min(t + step, total):6.1f}s  {words or '(no vocals)'}", flush=True)
        t += step
    shutil.rmtree(tmp, ignore_errors=True)
    jsave(run / "timeline.json", {"duration": total, "step": step, "windows": rows})
    print(f"wrote {run / 'timeline.json'} (Whisper can hallucinate short phrases like 'Thank you.' on instrumentals)")


def cmd_check(run):
    plan, errors = load_plan(run)
    for s in plan["shots"]:
        e = engine(plan, s) if s["type"] in ("sing", "perform") else "?"
        print(f"{s['start']:7.2f}s +{float(s['dur']):4.2f}s  {s['type']:7s} {e:12s} set={s.get('set')}  {s.get('prompt', '')[:60]}")
    state = jload(run / "state.json", {"done": {}}) or {"done": {}}
    print(f"\n{len(plan['shots'])} shots, {plan['song_end'] - float(plan.get('song_start') or 0):.1f}s of song, "
          f"ETA ~{eta_seconds(plan, state) / 60:.0f} min on the B50")
    print(f"lip-sync engine: {plan.get('lipsync', 'minimax')}; vocals separation: "
          f"{'Demucs' if has_node('DemucsSeparate') else 'not available (full mix)'}")
    if errors:
        print("ERRORS:\n  " + "\n  ".join(errors))
        sys.exit(1)
    print("plan OK")


def cmd_start(run, preview_only=False):
    state = jload(run / "state.json", {}) or {}
    if state.get("pid"):
        try:
            os.kill(state["pid"], 0)
            print(f"already running (pid {state['pid']}); use status")
            return
        except OSError:
            pass
    _, errors = load_plan(run)
    if errors:
        raise SystemExit("plan errors:\n  " + "\n  ".join(errors))
    out = open(run / "worker.out", "a")
    p = subprocess.Popen([sys.executable, __file__, "preview-work" if preview_only else "work", str(run)], stdout=out, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    print(f"started worker pid {p.pid}; poll with: python3 {__file__} status {run}")


def cmd_status(run):
    plan, _ = load_plan(run)
    state = jload(run / "state.json", {}) or {}
    done = state.get("done", {})
    clips = [s for s in plan["shots"] if s["id"] in done]
    alive = False
    if state.get("pid"):
        try:
            os.kill(state["pid"], 0)
            alive = True
        except OSError:
            pass
    print(f"stage: {state.get('stage', 'not started')}  worker: {'running' if alive else 'not running'}")
    print(f"clips: {len(clips)}/{len(plan['shots'])}  set plates: "
          f"{sum(1 for k in done if k.startswith('set_'))}/{len(plan.get('sets', {}))}  lip-sync: {plan.get('lipsync', 'minimax')}")
    if state.get("preview"):
        print(f"PREVIEW (character + set plates): {state['preview']}")
    if state.get("started"):
        print(f"elapsed: {(time.time() - state['started']) / 60:.1f} min  remaining ETA: ~{eta_seconds(plan, state) / 60:.0f} min")
    if state.get("error"):
        print(f"ERROR: {state['error']}  (fix, then `start` again to resume)")
    if state.get("final"):
        print(f"FINAL: {state['final']['path']} ({state['final']['duration']}s)\nURL: {state['final']['url']}")
    logf = run / "log.txt"
    if logf.exists():
        print("--- last log lines ---")
        print("\n".join(logf.read_text().splitlines()[-6:]))


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    cmd, run = sys.argv[1], Path(sys.argv[2]).resolve()
    if cmd == "new":
        cmd_new(run, sys.argv[3])
    elif cmd == "timeline":
        cmd_timeline(run, float(sys.argv[3]) if len(sys.argv) > 3 else 4.0)
    elif cmd == "check":
        cmd_check(run)
    elif cmd == "start":
        cmd_start(run)
    elif cmd == "preview":
        cmd_start(run, preview_only=True)
    elif cmd == "preview-work":
        work(run, preview_only=True)
    elif cmd == "status":
        cmd_status(run)
    elif cmd == "assemble":
        assemble(run)
    elif cmd == "work":
        work(run)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
