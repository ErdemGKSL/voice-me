#!/bin/bash
cd /content/eval
python3 -m venv /content/evalenv --system-site-packages
pip freeze 2>/dev/null | grep -i -E '^(torch|torchaudio|numpy|onnxruntime|scipy|librosa|transformers|pandas|pyarrow)==' > constraints.txt
export CUDA_VISIBLE_DEVICES=""
for p in jiwer rapidfuzz praat-parselmouth pyworld resemblyzer faster-whisper; do
  nice -n 19 /content/evalenv/bin/pip install -c constraints.txt $p > pip_$p.log 2>&1; echo "$p rc=$?" >> setup_status.txt
done
echo DONE >> setup_status.txt
