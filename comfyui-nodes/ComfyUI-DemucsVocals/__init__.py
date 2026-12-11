"""Demucs source separation as a ComfyUI node (vocals stem for lip-sync models).

Demucs 4.1.0 (MIT, github.com/adefossez/demucs). Weights download once into the HF cache
(/root/.cache, a host volume). Runs on CPU by default so the GPU stays free for diffusion.
"""

import logging

import torch

log = logging.getLogger("ComfyUI-DemucsVocals")
_MODELS = {}


def _model(name):
    if name not in _MODELS:
        from demucs.pretrained import get_model
        m = get_model(name)
        m.eval()
        _MODELS[name] = m
    return _MODELS[name]


class DemucsSeparate:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "audio": ("AUDIO",),
            "model": (["htdemucs", "htdemucs_ft"], {"default": "htdemucs"}),
            "stem": (["vocals", "no_vocals", "drums", "bass", "other"], {"default": "vocals"}),
            "device": (["cpu", "xpu"], {"default": "cpu"}),
        }}

    RETURN_TYPES = ("AUDIO",)
    FUNCTION = "separate"
    CATEGORY = "audio"
    DESCRIPTION = "Split music into stems with Demucs and return one stem (default: vocals)."

    def separate(self, audio, model, stem, device):
        from demucs.apply import apply_model
        import torchaudio.functional as AF

        m = _model(model)
        wav = audio["waveform"].float()  # B, C, T
        sr = audio["sample_rate"]
        if wav.shape[1] == 1:
            wav = wav.repeat(1, 2, 1)
        elif wav.shape[1] > 2:
            wav = wav[:, :2]
        if sr != m.samplerate:
            wav = AF.resample(wav, sr, m.samplerate)
        ref = wav.mean(1)
        mean, std = ref.mean(-1, keepdim=True)[:, None], ref.std(-1, keepdim=True)[:, None] + 1e-8
        with torch.inference_mode():
            out = apply_model(m, (wav - mean) / std, device=device, split=True, overlap=0.25, progress=False)
        out = out * std[:, None] + mean[:, None]  # B, S, C, T
        names = list(m.sources)
        if stem == "no_vocals":
            res = out[:, [i for i, n in enumerate(names) if n != "vocals"]].sum(1)
        else:
            res = out[:, names.index(stem)]
        return ({"waveform": res.cpu().contiguous(), "sample_rate": m.samplerate},)


NODE_CLASS_MAPPINGS = {"DemucsSeparate": DemucsSeparate}
NODE_DISPLAY_NAME_MAPPINGS = {"DemucsSeparate": "Demucs separate (vocals)"}
