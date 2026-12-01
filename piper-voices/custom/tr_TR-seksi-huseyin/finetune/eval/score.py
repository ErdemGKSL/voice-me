
# score.py: (1) --ref : referans onbellegi  (2) --label L --wavdir D --set CSV : bir modelin tum olculeri
import os, sys, argparse, pickle, time, glob
os.environ["CUDA_VISIBLE_DEVICES"] = ""
sys.path.insert(0, "/content/eval")
import numpy as np, pandas as pd
import evalib as E
EV = "/content/eval"; REFWAV = "/content/dataset/wavs"

def torch_setup(n=16):
    import torch; torch.set_num_threads(n); return torch

def embed_many(paths, enc=None):
    from resemblyzer import VoiceEncoder, preprocess_wav
    from scipy.signal import resample_poly
    enc = enc or VoiceEncoder("cpu", verbose=False)
    out = []
    for p in paths:
        x = E.load_wav(p); x16 = resample_poly(x, 320, 441).astype(np.float32)
        try: out.append(enc.embed_utterance(preprocess_wav(x16)))
        except Exception: out.append(np.full(256, np.nan, np.float32))
    return np.array(out)

def prep_ref(procs=16):
    torch_setup(); m = E.load_ctc()
    df = pd.read_csv(f"{EV}/sets/train_ref.csv", dtype={"id": str}); ex = pd.read_csv(f"{EV}/sets/spk_extra.csv", dtype={"id": str})
    paths = [f"{REFWAV}/{i}.wav" for i in df.id]
    t0 = time.time(); lps = E.ctc_logp_many(paths, m); print("ref CTC", round(time.time() - t0), "sn", flush=True)
    tg = []
    for i, r in df.iterrows():
        p = f"{REFWAV}/{r.id}.wav"
        tg.append(E.norm_text(E.greedy_text(lps[p])) if E.has_digit_or_abbr(r.text) else r.target)
    df["target"] = tg; df["has_digit"] = df.text.map(E.has_digit_or_abbr)
    items = [(r.id, f"{REFWAV}/{r.id}.wav", lps[f"{REFWAV}/{r.id}.wav"], r.target) for r in df.itertuples()]
    t0 = time.time(); res = E.run_pool(E.work_ref, items, None, procs); print("ref analiz", round(time.time() - t0), "sn", flush=True)
    ref = {d["id"]: d for d in res}
    pickle.dump(ref, open(f"{EV}/cache/ref_analysis.pkl", "wb"))
    pickle.dump({r.id: lps[f"{REFWAV}/{r.id}.wav"] for r in df.itertuples()}, open(f"{EV}/cache/ref_logp.pkl", "wb"))
    df.to_csv(f"{EV}/sets/train_ref.csv", index=False)
    for nm in ("fast", "confirm"):
        s = pd.read_csv(f"{EV}/sets/{nm}.csv", dtype={"id": str}); s = s[["id"]].merge(df, on="id"); s.to_csv(f"{EV}/sets/{nm}.csv", index=False)
    t0 = time.time()
    emb = embed_many(paths); embx = embed_many([f"{REFWAV}/{i}.wav" for i in ex.id])
    cen = np.nanmean(np.vstack([emb, embx]), 0); cen /= np.linalg.norm(cen)
    np.savez(f"{EV}/cache/ref_emb.npz", ids=np.array(df.id), emb=emb, centroid=cen)
    print("ref emb", round(time.time() - t0), "sn")

def ref_again(procs=16):
    df = pd.read_csv(f"{EV}/sets/train_ref.csv", dtype={"id": str}); lps = pickle.load(open(f"{EV}/cache/ref_logp.pkl", "rb"))
    items = [(r.id, f"{REFWAV}/{r.id}.wav", lps[r.id], r.target) for r in df.itertuples()]
    res = E.run_pool(E.work_ref, items, None, procs); pickle.dump({d["id"]: d for d in res}, open(f"{EV}/cache/ref_analysis.pkl", "wb")); print("ref analiz yenilendi")

def score(label, wavdir, setcsv, procs=16, tag=None, reuse=False):
    tag = tag or os.path.basename(setcsv).replace(".csv", "")
    df = pd.read_csv(setcsv, dtype={"id": str}); paths = [f"{wavdir}/{i}.wav" for i in df.id]
    cf = f"{EV}/results/cache_{label}_{tag}.pkl"
    if reuse and os.path.exists(cf): lps, emb0 = pickle.load(open(cf, "rb")); tc = 0
    else:
        torch_setup(); m = E.load_ctc(); t0 = time.time(); lps = E.ctc_logp_many(paths, m); tc = time.time() - t0; emb0 = None
    items = [(r.id, f"{wavdir}/{r.id}.wav", lps[f"{wavdir}/{r.id}.wav"], r.target) for r in df.itertuples()]
    t0 = time.time(); res = E.run_pool(E.work_pair, items, f"{EV}/cache/ref_analysis.pkl", procs); ta = time.time() - t0
    z = np.load(f"{EV}/cache/ref_emb.npz", allow_pickle=True); ridx = {i: k for k, i in enumerate(z["ids"])}
    t0 = time.time(); emb = emb0 if emb0 is not None else embed_many(paths); te = time.time() - t0
    os.makedirs(f'{EV}/results', exist_ok=True); pickle.dump((lps, emb), open(cf, 'wb'))
    rows = []; toks = []
    for r, e, o in zip(df.itertuples(), emb, res):
        er = z["emb"][ridx[r.id]]; en = lambda v: v / (np.linalg.norm(v) + 1e-9)
        row = {k: v for k, v in o.items() if k not in ("toks", "ltas", "ltas_ref")}
        row.update(model=label, set=tag, stratum=r.stratum, has_digit=bool(r.has_digit), n_chars=len(r.target),
                   spk_cos_ref=float(en(e) @ en(er)), spk_cos_centroid=float(en(e) @ z["centroid"]),
                   ref_bad=bool(row["cer_ref"] > 0.30))
        for k, v in enumerate(o["ltas"]): row[f"ltas_{k}"] = v
        for k, v in enumerate(o["ltas_ref"]): row[f"ltasr_{k}"] = v
        rows.append(row)
        for t in o["toks"]: toks.append(dict(t, model=label, id=r.id))
    pu = pd.DataFrame(rows); pc = pd.DataFrame(toks)
    os.makedirs(f"{EV}/results", exist_ok=True)
    pu.to_parquet(f"{EV}/results/{label}_{tag}.per_utt.parquet"); pc.to_parquet(f"{EV}/results/{label}_{tag}.per_char.parquet")
    print(f"SCORE {label} n={len(pu)} ctc={tc:.0f}s analiz={ta:.0f}s emb={te:.0f}s", flush=True)
    return pu, pc

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--ref", action="store_true"); ap.add_argument("--label"); ap.add_argument("--wavdir"); ap.add_argument("--set")
    ap.add_argument("--procs", type=int, default=16); ap.add_argument("--reuse", action="store_true"); ap.add_argument("--ref_analysis_only", action="store_true"); a = ap.parse_args()
    os.makedirs(f"{EV}/cache", exist_ok=True)
    if a.ref_analysis_only: ref_again(a.procs)
    elif a.ref: prep_ref(a.procs)
    else: score(a.label, a.wavdir, a.set, a.procs, reuse=a.reuse)
