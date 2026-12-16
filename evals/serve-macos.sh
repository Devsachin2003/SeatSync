#!/bin/sh
# Optional Apple Silicon inference. Run from the repository root.
set -eu
test "$(uname -sm)" = "Darwin arm64" || { echo "Requires macOS on Apple Silicon" >&2; exit 1; }
mkdir -p .model-cache
cd .model-cache
fetch() {
    file=$1
    sha=$2
    url=$3
    if [ ! -f "$file" ]; then
        curl -fSL --retry 2 "$url" -o "$file.part"
        echo "$sha  $file.part" | shasum -a 256 -c -
        mv "$file.part" "$file"
    fi
    echo "$sha  $file" | shasum -a 256 -c -
}
fetch llama.tar.gz 284cb96e84cfe0102c3d47f0f28fca7098fb5c35aa320a63e8f349e44d2a332f \
    https://github.com/ggml-org/llama.cpp/releases/download/b13358/llama-b13358-bin-macos-arm64.tar.gz
fetch model.gguf 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e \
    https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf
tar -xzf llama.tar.gz
exec ./llama-b13358/llama-server -m model.gguf --host 127.0.0.1 --port 18081 -c 2048 -np 1 --no-webui --log-disable
