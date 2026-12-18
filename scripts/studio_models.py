"""Install the tested Apple Silicon releases. No API keys or model server required."""
import argparse
import concurrent.futures
import hashlib
from pathlib import Path
import os
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path.home() / ".local/share/local-agent"
NANO = ROOT / "mistral-5-nano"
QWEN = Path.home() / ".night-elves/qwen4"
INKLING = ROOT / "inkling/Inkling-2-Mini-Q4_K_M.gguf"
HF = "https://huggingface.co/"
RELEASE = "https://github.com/ggml-org/llama.cpp/releases/download/"
NANO_URL = (HF + "ggml-org/NemoChonk-Nano-95B-A7B-Preview-GGUF/resolve/"
            "5b23cecc099385045e5a93341377e3996b42a536/")
QWEN_URL = (HF + "lmstudio-community/Qwen4-35B-A3B-GGUF/resolve/"
            "bfb8d610311d828f233e15a756c7e99210ec1bf2/")
INKLING_URL = (HF + "lmstudio-community/Inkling-2-Mini-GGUF/resolve/"
               "23c938b028945d4b0fa9f71fb603b5cd1a683e71/")
# Directory, release, cached archive name, SHA-256, weight source, (file, bytes, SHA-256).
SERVERS = (
    (NANO, "b13467", "llama-b13467-bin-macos-arm64.tar.gz",
     "222cafe2982f0f5b51a3337e1fc2b88d4f314cb67a0616746c043ef41032e522", NANO_URL, (
         ("NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf", 59897383776,
          "52fdf74c8b99e85edf99ba063331668c2001119cc6b1c3d505ac723499928115"),
         ("mmproj-NemoChonk-Nano-95B-A7B-Preview-BF16.gguf", 3375478720,
          "89b57b7d5c2a9b0085b7ea87cef42567d34dcf51c0918cce0d7f29bcd18fc4fd"))),
    (QWEN, "b13407", "llama.tar.gz",
     "bba429332ca6a3f5f3f08b071998f5157049c3fd9dedfd4cf3da2d31ebe2ac5d", QWEN_URL, (
         ("Qwen4-35B-A3B-Q4_K_M.gguf", 36078191840,
          "f471cd0986419792f35f7f8459f710490375c91eec7960a3a72bbde8fd50b88b"),
         ("mmproj-Qwen4-35B-A3B-BF16.gguf", 902821984,
          "af28c20c2a8a0f2f1779f0bef109178724cac9c6c257e17d2e178c217c55e26a"))),
)
CHUNK = 32 << 20
CURL = ["curl", "--proto", "=https", "--connect-timeout", "20", "--max-time", "240",
        "--retry", "5", "--retry-all-errors", "-fsSL"]


def verify(path, sha):
    print("Checking", path.name, flush=True)
    with path.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    if actual != sha:
        raise ValueError(f"SHA-256 mismatch for {path}. Move it aside and retry.")


def piece(url, start, end, dest):
    status = subprocess.check_output([*CURL, "-r", f"{start}-{end-1}", "--max-filesize",
                                      str(end-start), "-o", str(dest), "-w", "%{http_code}", url])
    if status != b"206" or dest.stat().st_size != end-start:
        raise ValueError(f"Invalid response for bytes {start}-{end-1} of {url}")
    return dest


def fetch(url, path, sha, size=None):
    """Append complete ranges in order. A retry resumes at the last byte written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        verify(path, sha)
        return
    target = path.with_name(path.name + ".partial")
    print("Downloading", path.name, flush=True)
    if size is None:
        subprocess.run([*CURL, "-o", str(target), url], check=True)
    else:
        offset = target.stat().st_size if target.exists() else 0
        if offset > size:
            raise ValueError(f"Oversized download {target}")
        if shutil.disk_usage(path.parent).free < size - offset + 8 * CHUNK:
            raise OSError(f"Insufficient space for {path.name}")
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp, target.open("ab") as f:
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                for pos in range(offset, size, CHUNK * 6):
                    jobs = [pool.submit(piece, url, i, min(size, i + CHUNK), Path(tmp)/str(i))
                            for i in range(pos, min(size, pos + CHUNK * 6), CHUNK)]
                    for job in jobs:
                        part = job.result()
                        with part.open("rb") as src:
                            shutil.copyfileobj(src, f)
                        part.unlink()
                    print(f"  {f.tell()/1e9:.2f} of {size/1e9:.2f} GB", flush=True)
    verify(target, sha)
    target.replace(path)


def install_server(dest, version, archive, sha, source, weights):
    runtime = dest / "runtime"
    package = runtime / archive
    fetch(f"{RELEASE}{version}/llama-{version}-bin-macos-arm64.tar.gz", package, sha)
    binary = runtime / f"llama-{version}" / "llama-server"
    if not binary.exists():
        with tarfile.open(package) as tar:
            tar.extractall(runtime, filter="data")
    if not os.access(binary, os.X_OK):
        raise RuntimeError(f"Missing executable {binary}")
    for name, size, digest in weights:
        fetch(source + name, runtime / name, digest, size)


def install_inkling():
    sha = "dac3702abcb5684cbcb1fbd148d94b2d531283be974630ac61964d194db483de"
    old = Path.home() / ".lmstudio/models/lmstudio-community/Inkling-2-Mini-GGUF" / INKLING.name
    if not INKLING.exists() and old.is_file():
        verify(old, sha)
        INKLING.parent.mkdir(parents=True, exist_ok=True)
        os.link(old, INKLING)
    else:
        fetch(INKLING_URL + INKLING.name, INKLING, sha, 17478094048)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=("servers", "inkling"))
    if parser.parse_args().component == "inkling":
        install_inkling()
    else:
        for server in SERVERS:
            install_server(*server)
