
# synth_many.py --model X.onnx --set sets/fast.csv --out out/m/fast [--procs 8] [--config path]
import os, sys, argparse, json, wave, time
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ.setdefault("OMP_NUM_THREADS", "2")
sys.path.insert(0, "/content"); sys.path.insert(0, "/content/piper1-gpl/src")
import numpy as np, pandas as pd
ap = argparse.ArgumentParser()
ap.add_argument("--model"); ap.add_argument("--set"); ap.add_argument("--out")
ap.add_argument("--config", default="/content/eval/m.onnx.json"); ap.add_argument("--procs", type=int, default=8)
a = ap.parse_args()
V = {}
def init():
    import onnxruntime as ort
    from dizge_phonemizer import DizgePhonemizer
    from piper import PiperVoice
    dz = DizgePhonemizer("/content/dizge/model.onnx", "/content/dizge/vocab.json", intra_threads=2)
    cfg = json.load(open(a.config, encoding="utf-8")); vn = cfg.get("espeak", {}).get("voice", "tr")
    PiperVoice.phonemize = lambda self, text: dz.phonemize(vn, text)
    v = PiperVoice.load(a.model, config_path=a.config, use_cuda=False)
    so = ort.SessionOptions(); so.intra_op_num_threads = 2
    v.session = ort.InferenceSession(a.model, sess_options=so, providers=["CPUExecutionProvider"])
    V["v"] = v
def work(it):
    uid, text = it; v = V["v"]; t0 = time.time(); bufs = []; sr = 22050
    for ch in v.synthesize(text):
        bufs.append(ch.audio_int16_bytes); sr = ch.sample_rate
    b = b"".join(bufs)
    with wave.open(os.path.join(a.out, uid + ".wav"), "wb") as w:
        w.setframerate(sr); w.setsampwidth(2); w.setnchannels(1); w.writeframes(b)
    dur = len(b) / 2 / sr
    return uid, dur, time.time() - t0
if __name__ == "__main__":
    import multiprocessing as mp
    os.makedirs(a.out, exist_ok=True)
    df = pd.read_csv(a.set, dtype={"id": str})
    items = list(zip(df.id, df.text))
    t0 = time.time()
    with mp.get_context("fork").Pool(a.procs, initializer=init) as p:
        res = p.map(work, items, chunksize=2)
    tot = sum(r[1] for r in res)
    print("SYNTH %d cumle %.0f sn ses %.0f sn duvar RTF-cpu %.3f" % (len(res), tot, time.time() - t0, sum(r[2] for r in res) / tot))
