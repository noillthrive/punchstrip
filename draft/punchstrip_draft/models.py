"""Model stages that run inside this component's venv: Demucs separation and Beat This beat tracking.

Both are imported lazily, so the rest of the package (grid, report, MIDI, tests) works without torch.
Weights are never bundled: Demucs fetches htdemucs_ft from Hugging Face (HF_HOME), Beat This fetches final0 from
its authors' server (TORCH_HOME). `fetch-models` (setup) downloads both once; after that both run offline.
"""
from __future__ import annotations

import os
import random
import time
from pathlib import Path

import numpy as np

from .config import SetupError

STEMS = ("drums", "bass", "other", "vocals")


def _device(cpu: bool) -> str:
    import torch
    return "cpu" if cpu or not torch.cuda.is_available() else "cuda"


def set_model_env(env: dict) -> None:
    for k, v in env.items():
        os.environ[k] = v
        Path(v).mkdir(parents=True, exist_ok=True)


def _need_weights(kind: str, name: str) -> None:
    """Fail before loading torch when the weights were never fetched (nothing is downloaded during a run)."""
    if kind == "demucs":
        root = Path(os.environ.get("HF_HOME", "")) / "hub"
        hf = {"htdemucs_ft": "models--adefossez--HTDemucs-ft", "htdemucs_6s": "models--adefossez--HTDemucs-6s",
              "htdemucs": "models--adefossez--HTDemucs"}.get(name)
        if hf and os.environ.get("HF_HOME") and not (root / hf).exists():
            raise SetupError(f"Demucs 가중치 '{name}'이(가) 없습니다({root}). 먼저 fetch-models를 실행하세요.")
    else:
        ck = Path(os.environ.get("TORCH_HOME", "")) / "hub" / "checkpoints" / f"beat_this-{name}.ckpt"
        if os.environ.get("TORCH_HOME") and not ck.exists():
            raise SetupError(f"Beat This 가중치가 없습니다({ck}). 먼저 fetch-models를 실행하세요.")


def _scale(wav, mean_is_gone: bool):
    """(offset, deviation) that normalise the mix (channels x samples, a torch tensor) for Demucs: those of the channel
    mean, as Demucs's own front end takes them. When the channels cancel (audio.mean_is_gone), the deviation of the mean
    goes to zero while the sound is still there (input divided by 1e-8, stems multiplied by 0): then the deviation is
    the one of the channels themselves, pooled."""
    ref = wav.mean(0)
    return ref.mean(), wav.std(1).square().mean().sqrt() if mean_is_gone else ref.std()


def separate(mix_wav: Path, out_dir: Path, model_name: str = "htdemucs_ft", cpu: bool = False,
             offline: bool = True, shifts: int = 2) -> dict:
    """Demucs v4 on the canonical mix -> out_dir/<stem>.wav (44.1 kHz stereo float). `shifts` random time shifts are
    averaged (Demucs's own quality setting; 2 on GPU by default); the shifts are seeded, so a run is repeatable."""
    import soundfile as sf
    if offline:
        _need_weights("demucs", model_name)
    try:
        import torch
        from demucs.apply import apply_model
        from demucs.pretrained import get_model
    except ImportError as e:
        raise SetupError(f"Demucs를 불러오지 못했습니다({e}). setup-draft로 가상환경을 만들었는지 확인하세요.") from e
    if offline:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    dev = _device(cpu)
    y, sr = sf.read(str(mix_wav), always_2d=True, dtype="float32")
    t0 = time.perf_counter()
    try:
        model = get_model(model_name)
    except Exception as e:  # noqa: BLE001
        raise SetupError(f"Demucs 모델 '{model_name}'을(를) 불러오지 못했습니다({type(e).__name__}: {str(e)[:200]}). "
                         "먼저 'fetch-models'를 실행해 가중치를 받으세요.") from e
    model.eval()
    t_load = time.perf_counter() - t0
    wav = torch.from_numpy(y.T.copy())
    from .audio import mean_is_gone
    mu, sd = _scale(wav, mean_is_gone(mix_wav))
    x = ((wav - mu) / (sd + 1e-8))[None]
    random.seed(0)
    torch.manual_seed(0)
    t1 = time.perf_counter()
    with torch.no_grad():
        out = apply_model(model, x, device=dev, shifts=shifts, split=True, overlap=0.25, progress=False)[0]
    t_sep = time.perf_counter() - t1
    out = out * sd + mu
    for i, s in enumerate(model.sources):
        if s in STEMS:
            sf.write(str(out_dir / f"{s}.wav"), out[i].cpu().numpy().T.astype(np.float32), sr, subtype="FLOAT")
    gpu_mb = round(torch.cuda.max_memory_allocated() / 2**20) if dev == "cuda" else 0
    del model
    if dev == "cuda":
        torch.cuda.empty_cache()
    return {"model": model_name, "stems": list(STEMS), "shifts": shifts, "_meta": {"device": dev, "load_s": round(t_load, 2),
                                                                 "separate_s": round(t_sep, 2), "gpu_peak_mb": gpu_mb}}


def beats(mix_wav: Path, cpu: bool = False, checkpoint: str = "final0") -> dict:
    """Beat This! on the full mix -> {beats, downbeats} in seconds."""
    _need_weights("beat_this", checkpoint)
    try:
        from beat_this.inference import Audio2Beats
    except ImportError as e:
        raise SetupError(f"Beat This를 불러오지 못했습니다({e}). setup-draft로 가상환경을 만들었는지 확인하세요.") from e
    dev = _device(cpu)
    from .audio import read_mono
    y, sr = read_mono(mix_wav)
    t0 = time.perf_counter()
    try:
        a2b = Audio2Beats(checkpoint_path=checkpoint, device=dev, dbn=False)
    except Exception as e:  # noqa: BLE001
        raise SetupError(f"Beat This 가중치 '{checkpoint}'을(를) 불러오지 못했습니다({type(e).__name__}). "
                         "먼저 'fetch-models'를 실행하세요.") from e
    t1 = time.perf_counter()
    b, d = a2b(y, sr)
    t2 = time.perf_counter()
    return {"beats": [float(x) for x in b], "downbeats": [float(x) for x in d], "checkpoint": checkpoint,
            "_meta": {"device": dev, "load_s": round(t1 - t0, 2), "infer_s": round(t2 - t1, 2)}}


def fetch(models_dir: Path, which=("htdemucs_ft", "final0")) -> list[str]:
    """Download the weights into models_dir (needs the network once). Returns log lines."""
    set_model_env({"TORCH_HOME": str(models_dir / "torch"), "HF_HOME": str(models_dir / "hf")})
    os.environ.pop("HF_HUB_OFFLINE", None)
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"     # Windows without developer mode: copies, not links
    import warnings
    warnings.filterwarnings("ignore", message=".*symlink.*")
    lines = []
    if "htdemucs_ft" in which:
        from demucs.pretrained import get_model
        get_model("htdemucs_ft")
        lines.append("htdemucs_ft: ok (huggingface.co/adefossez/HTDemucs-ft)")
    if "final0" in which:
        from beat_this.inference import Audio2Beats
        Audio2Beats(checkpoint_path="final0", device="cpu", dbn=False)
        lines.append("Beat This final0: ok (cloud.cp.jku.at, the authors' server)")
    return lines
