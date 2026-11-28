"""Narrate voice/partN.txt with Kokoro or Piper (both free, open-weight TTS that run on your own computer).
  python narrate.py all                     every part
  python narrate.py 2 3 --voice bm_george   only parts 2 and 3, another Kokoro voice
  python narrate.py all --engine piper --voice sq_arben   Piper, Albanian male voice
  python narrate.py sample "Text" --voice af_heart   try a voice -> voice/sample_<voice>.wav
Writes voice/partN_v01.wav, then v02, v03 ... Old takes are never overwritten.

Text tips (see references/narration.md): spell out years and numbers the way they should be said
("twenty twenty-six", "February twenty-eighth"), one sentence per line is fine, a blank line = a longer pause.

Kokoro voices (English, Spanish, French, Hindi, Italian, Portuguese, Japanese, Chinese):
  am_michael, am_fenrir, am_puck (US male) · af_heart, af_bella (US female) · bm_george, bm_fable (UK male) · bf_emma (UK female)

Piper voices (--engine piper, or a --voice of the forms below): any language Kokoro doesn't cover, at
lower audio quality. Pick one by:
  --voice sq_arben                 a short name from PIPER_VOICES below (auto-downloaded once, cached)
  --voice en_US-lessac-medium      any voice name from https://huggingface.co/rhasspy/piper-voices (auto-downloaded)
  --voice /path/to/voice.onnx      a local .onnx (with a matching .onnx.json next to it)
A --voice starting with one of those forms switches the engine to Piper automatically; --engine piper
forces it. Browse more community voices (incl. other languages) on Hugging Face and pass their repo id
as NAMESPACE/repo:sub/path/to/voice.onnx."""
import os, sys, re, argparse
import numpy as np, soundfile as sf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from project import cfg, root, parts, next_version

# Curated short names -> (huggingface repo, path within it to the .onnx). The .onnx.json sits next to it.
# Add more by browsing https://huggingface.co/rhasspy/piper-voices (50+ languages) or any community repo
# and passing its "repo:path" directly as --voice (see module docstring).
PIPER_VOICES = {
    # Albanian (sq_AL), community voices by edonseki, CC-licensed: https://huggingface.co/edonseki/folsh.ai
    "sq_arben": ("edonseki/folsh.ai", "arben/sq_AL-arben-medium.onnx"),   # male
    "sq_arta":  ("edonseki/folsh.ai", "arta/sq_AL-arta-medium.onnx"),     # female
    "sq_dren":  ("edonseki/folsh.ai", "dren/sq_AL-dren-medium.onnx"),     # male
    "sq_edon":  ("edonseki/folsh.ai", "edon/sq_AL-edon-medium.onnx"),     # male
}
PIPER_CACHE = os.path.expanduser(os.environ.get("DOC_CACHE", "~/.cache/map-documentary-maker")) + "/piper_voices"


def is_piper_voice(v):
    return v in PIPER_VOICES or v.endswith(".onnx") or re.match(r"^[\w.-]+/[\w.-]+:", v) or os.sep in v


def resolve_piper_model(v):
    """Returns a local .onnx path, downloading it (and its .onnx.json) into PIPER_CACHE if needed."""
    if os.path.exists(v):
        return v  # local path already on disk
    if v in PIPER_VOICES:
        repo, path = PIPER_VOICES[v]
    elif ":" in v:
        repo, path = v.split(":", 1)
    else:
        sys.exit(f"Unknown Piper voice '{v}'. Use a name from PIPER_VOICES, a local .onnx path, "
                  f"or 'namespace/repo:path/to/voice.onnx' (see narrate.py's docstring).")
    import requests
    os.makedirs(PIPER_CACHE, exist_ok=True)
    out = os.path.join(PIPER_CACHE, os.path.basename(path))
    for suffix in ("", ".json"):
        dest = out + suffix
        if os.path.exists(dest):
            continue
        url = f"https://huggingface.co/{repo}/resolve/main/{path}{suffix}"
        r = requests.get(url, timeout=120, stream=True)
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
    return out


ap = argparse.ArgumentParser()
ap.add_argument("what", nargs="+", help='"all", part numbers, or: sample "text"')
ap.add_argument("--voice"); ap.add_argument("--speed", type=float)
ap.add_argument("--engine", choices=["kokoro", "piper"], help="default: kokoro, unless --voice looks like a Piper voice")
a = ap.parse_args()

c = cfg()
voice = a.voice or c["voice"]; speed = a.speed or c["speed"]
engine = a.engine or c.get("engine") or ("piper" if is_piper_voice(voice) else "kokoro")

if engine == "kokoro":
    SR = 24000
    from kokoro import KPipeline
    pipe = KPipeline(lang_code=voice[0], repo_id="hexgrad/Kokoro-82M")

    def speak(paras):
        out = [np.zeros(int(SR * 0.15), np.float32)]
        for p in paras:
            for _, _, audio in pipe(p, voice=voice, speed=speed, split_pattern=None):
                out.append(audio.numpy() if hasattr(audio, "numpy") else np.asarray(audio))
            out.append(np.zeros(int(SR * 0.35), np.float32))
        wav = np.concatenate(out)
        return wav / max(1e-6, np.abs(wav).max()) * 0.89
else:
    from piper import PiperVoice
    model_path = resolve_piper_model(voice)
    pvoice = PiperVoice.load(model_path)
    SR = pvoice.config.sample_rate

    def speak(paras):
        out = [np.zeros(int(SR * 0.15), np.float32)]
        for p in paras:
            for chunk in pvoice.synthesize(p, syn_config=__import__("piper.config", fromlist=["SynthesisConfig"]).SynthesisConfig(length_scale=1.0 / speed)):
                out.append(chunk.audio_int16_array.astype(np.float32) / 32768.0)
            out.append(np.zeros(int(SR * 0.35), np.float32))
        wav = np.concatenate(out)
        return wav / max(1e-6, np.abs(wav).max()) * 0.89

vd = os.path.join(root(), "voice"); os.makedirs(vd, exist_ok=True)
if a.what[0] == "sample":
    p = os.path.join(vd, f"sample_{voice.replace('/', '_').replace(':', '_')}.wav")
    sf.write(p, speak([" ".join(a.what[1:])]), SR); print(p); sys.exit()

todo = parts() if a.what == ["all"] else [int(x) for x in a.what]
for n in todo:
    src = os.path.join(vd, f"part{n}.txt")
    paras = [p.strip().replace("\n", " ") for p in open(src).read().split("\n\n") if p.strip()]
    wav = speak(paras)
    out = next_version(os.path.join(vd, f"part{n}_v{{v}}.wav"))
    sf.write(out, wav, SR)
    print(f"part {n}: {len(wav) / SR:.1f}s  {engine}:{voice} x{speed}  -> {out}")
