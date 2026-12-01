
# evalib.py - TTS degerlendirme cekirdegi (EVAL_PLAN.md uygulamasi)
import os, re, json, math, pickle
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from math import gcd

SR = 22050; HOP = 256; NFFT = 1024; EPS = 1e-12
CTC_NAME = "mpoyraz/wav2vec2-xls-r-300m-cv7-turkish"
VOCAB = {"|": 4, "a": 6, "b": 7, "c": 8, "d": 9, "e": 10, "f": 11, "g": 12, "h": 13, "i": 14, "j": 15, "k": 16, "l": 17,
         "m": 18, "n": 19, "o": 20, "p": 21, "q": 22, "r": 23, "s": 24, "t": 25, "u": 26, "v": 27, "w": 28, "x": 29,
         "y": 30, "z": 31, "ç": 32, "ö": 33, "ü": 34, "ğ": 35, "ı": 36, "ş": 37}
ID2CH = {v: k for k, v in VOCAB.items()}
VOW = set("aeıioöuü"); FRIC = set("sşçfhjzv")
TARGETS = list("sşçfhjzvaeıioöuüğ")
FREQS = np.fft.rfftfreq(NFFT, 1.0 / SR)
LF = (FREQS >= 100) & (FREQS <= 4000)
HF = (FREQS >= 5000) & (FREQS <= 10000)
OCT_FC = [1000.0 * 2 ** (k / 3.0) for k in range(-9, 11)]

def norm_text(t):
    t = t.replace("İ", "i").replace("I", "ı").lower()
    for a, b in zip("âîû", "aiu"): t = t.replace(a, b)
    t = re.sub(r"['’`´]", "", t)
    t = re.sub(r"[^a-zçöüğışi ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def has_digit_or_abbr(t):
    return bool(re.search(r"\d", t) or re.search(r"\b[A-ZÇĞİÖŞÜ]{2,}\b", t))

def encode(target):
    ids, chs = [], []
    for ch in target:
        c = "|" if ch == " " else ch
        if c in VOCAB: ids.append(VOCAB[c]); chs.append(c)
    return ids, chs

def load_wav(p):
    x, sr = sf.read(p, dtype="float64")
    if x.ndim > 1: x = x.mean(1)
    if sr != SR:
        g = gcd(SR, sr); x = resample_poly(x, SR // g, sr // g)
    return x

# ---------------- CTC ----------------
def load_ctc():
    import torch
    from transformers import Wav2Vec2ForCTC
    m = Wav2Vec2ForCTC.from_pretrained(CTC_NAME).eval()
    return m

def ctc_logp_many(paths, m, bs=8):
    import torch
    order = []
    xs = {}
    for p in paths:
        x = load_wav(p)
        x16 = resample_poly(x, 320, 441).astype(np.float32)
        x16 = (x16 - x16.mean()) / np.sqrt(x16.var() + 1e-7)
        xs[p] = x16
    keys = sorted(paths, key=lambda p: len(xs[p]))
    out = {}
    for i in range(0, len(keys), bs):
        b = keys[i:i + bs]; L = max(len(xs[p]) for p in b)
        X = np.zeros((len(b), L), np.float32); A = np.zeros((len(b), L), np.int64)
        for j, p in enumerate(b): X[j, :len(xs[p])] = xs[p]; A[j, :len(xs[p])] = 1
        with torch.inference_mode():
            lg = m(torch.from_numpy(X), attention_mask=torch.from_numpy(A)).logits
            lp = torch.log_softmax(lg.float(), -1).numpy()
        for j, p in enumerate(b):
            n = int(m._get_feat_extract_output_lengths(torch.tensor(len(xs[p]))))
            out[p] = lp[j, :n].astype(np.float16)
    return out

def greedy_text(lp):
    ids = lp.argmax(-1); res = []; prev = -1
    for i in ids:
        if i != prev and i != 0: res.append(ID2CH.get(int(i), ""))
        prev = i
    return re.sub(r"\s+", " ", "".join(res).replace("|", " ")).strip()

def ctc_align(lp, tokens):
    lp = lp.astype(np.float32); T = len(lp); L = len(tokens); S = 2 * L + 1
    if L == 0 or T < L: return None
    ext = np.zeros(S, int); ext[1::2] = tokens
    e = lp[:, ext]; NEG = -1e30
    dp = np.full((T, S), NEG, np.float32); bp = np.zeros((T, S), np.int8)
    dp[0, 0] = e[0, 0]
    if S > 1: dp[0, 1] = e[0, 1]
    skip = np.zeros(S, bool); skip[2:] = (ext[2:] != 0) & (ext[2:] != ext[:-2])
    for t in range(1, T):
        a = dp[t - 1]
        c1 = np.concatenate([[NEG], a[:-1]]); c2 = np.concatenate([[NEG, NEG], a[:-2]]); c2 = np.where(skip, c2, NEG)
        best = a.copy(); arg = np.zeros(S, np.int8)
        m1 = c1 > best; best = np.where(m1, c1, best); arg[m1] = 1
        m2 = c2 > best; best = np.where(m2, c2, best); arg[m2] = 2
        dp[t] = best + e[t]; bp[t] = arg
    s = S - 1 if S == 1 or dp[T - 1, S - 1] >= dp[T - 1, S - 2] else S - 2
    if dp[T - 1, s] < -1e20: return None
    st = np.zeros(T, int)
    for t in range(T - 1, -1, -1):
        st[t] = s; s -= int(bp[t, s])
    return st

# ---------------- analiz ----------------
_MEL = None
def melfb():
    global _MEL
    if _MEL is None:
        import librosa
        _MEL = librosa.filters.mel(sr=SR, n_fft=NFFT, n_mels=80, fmin=0, fmax=SR / 2)
        _MEL = (_MEL, librosa.mel_frequencies(n_mels=80, fmin=0, fmax=SR / 2))
    return _MEL

def runs(mask):
    r = []; i = 0; n = len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]: j += 1
            r.append((i, j)); i = j + 1
        else: i += 1
    return r

def bark(f): return 26.81 * f / (1960.0 + f) - 0.53

def analyze(x, lp, target):
    import librosa, pyworld, parselmouth
    d = {}; raw = x
    d["nan_inf"] = bool(not np.all(np.isfinite(raw)))
    if d["nan_inf"]: raw = np.nan_to_num(raw)
    d["clip"] = float(np.mean(np.abs(raw) >= 0.999)); d["dc"] = float(abs(raw.mean()))
    x = raw - raw.mean(); n = len(x); d["dur_total"] = n / SR
    P = np.abs(librosa.stft(x, n_fft=NFFT, hop_length=HOP, window="hann", center=True)) ** 2
    T = P.shape[1]
    Pt = P.sum(0) + EPS; PLF = P[LF].sum(0) + EPS; PHF = P[HF].sum(0) + EPS
    top = np.argsort(Pt)[-max(1, int(0.3 * T)):]
    Lsp = 10 * np.log10(Pt[top].mean()); Llf = 10 * np.log10(PLF[top].mean())
    sil = 10 * np.log10(PLF) < Llf - 30
    nz = np.where(~sil)[0]
    if len(nz) == 0: nz = np.array([0, T - 1])
    s0, s1 = int(nz[0]), int(nz[-1]); d["s0"] = s0; d["s1"] = s1
    d["dur_speech"] = (s1 - s0 + 1) * HOP / SR
    d["Lsp"] = Lsp
    hfdb = 10 * np.log10(PHF)
    d["hf_floor_db"] = float(np.percentile(hfdb, 10) - Lsp)
    # pauses
    pr = runs(sil[s0:s1 + 1]); thr = int(math.ceil(0.15 * SR / HOP)); gl = int(math.ceil(1.0 * SR / HOP))
    pl = [b - a + 1 for a, b in pr if b - a + 1 >= thr]
    d["pause_n"] = len(pl); d["pause_total"] = sum(pl) * HOP / SR; d["long_gap"] = bool(any(v >= gl for v in pl))
    # cutoff (zaman alani)
    sp = x[s0 * HOP:(s1 + 1) * HOP]; sprms = 20 * np.log10(np.sqrt(np.mean(sp ** 2)) + 1e-9)
    tail = 20 * np.log10(np.sqrt(np.mean(x[-441:] ** 2)) + 1e-9)
    d["cutoff_energy"] = bool(tail > sprms - 30)
    # F0
    f0, t_ = pyworld.dio(x, SR, f0_floor=60.0, f0_ceil=400.0, frame_period=HOP / SR * 1000)
    f0 = pyworld.stonemask(x, f0, t_, SR)
    f0 = np.pad(f0, (0, max(0, T - len(f0))))[:T].astype(np.float32); d["f0"] = f0
    vo = f0 > 0
    vv = vo & ~sil
    st = 12 * np.log2(f0[vv] / 100.0) if vv.sum() > 3 else np.array([])
    d["f0_std_st"] = float(st.std()) if len(st) > 3 else np.nan
    if len(st) > 3:
        idx = np.where(vv)[0]; adj = np.diff(idx) == 1; dd = np.abs(np.diff(st))[adj]
        d["f0_jump_rate"] = float((dd > 4).mean()) if len(dd) else 0.0
    else: d["f0_jump_rate"] = np.nan
    # LTAS
    bp = []
    for fc in OCT_FC:
        m = (FREQS >= fc * 2 ** (-1 / 6)) & (FREQS < fc * 2 ** (1 / 6)); bp.append(m)
    if vv.sum() >= 5:
        Pm = P[:, vv].mean(1); d["ltas"] = np.array([10 * np.log10(Pm[m].sum() + EPS) - Lsp for m in bp], np.float32)
    else: d["ltas"] = np.full(len(bp), np.nan, np.float32)
    # mel
    mel, mf = melfb()
    M = mel @ P
    d["lmdb"] = (10 * np.log10(M + 1e-10) - Lsp)[:, s0:s1 + 1].astype(np.float32)
    from scipy.fft import dct
    d["mfcc"] = dct(np.log(M + 1e-10), axis=0, norm="ortho")[1:14][:, s0:s1 + 1].astype(np.float32)
    # hizalama
    tid, tch = encode(target)
    path = ctc_align(lp, tid) if lp is not None else None
    d["align_ok"] = path is not None
    sil2 = sil.copy()
    if path is not None:
        cs = []
        for j in range(len(tch)):
            if tch[j] == "|": continue
            fr = np.where(path == 2 * j + 1)[0]
            if len(fr): cs.append((fr.min() + fr.max() + 1) * 0.01)
        if cs:
            tt = np.arange(T) * HOP / SR; cs = np.array(cs)
            near = np.abs(tt[:, None] - cs[None, :]).min(1) <= 0.12
            sil2 = sil & ~near
    d["sil_hf_db"] = (10 * np.log10(PHF[sil2].mean()) - Lsp) if sil2.sum() >= 3 else np.nan
    d["n_sil2"] = int(sil2.sum())
    hyp = greedy_text(lp) if lp is not None else ""
    d["hyp"] = hyp
    d["toks"] = []
    vframes = []
    snd = parselmouth.Sound(x, SR)
    try:
        h = snd.to_harmonicity_cc(time_step=HOP / SR, minimum_pitch=60.0)
        harr = h.values[0]; hx = h.xs()
    except Exception:
        harr = None
    try: fm = snd.to_formant_burg(time_step=0.01, max_number_of_formants=5, maximum_formant=5000.0, window_length=0.025)
    except Exception: fm = None
    if path is not None:
        spans = {}
        for t, s in enumerate(path):
            if s % 2 == 1: spans.setdefault((s - 1) // 2, []).append(t)
        letters = [j for j, c in enumerate(tch) if c != "|"]
        C = []
        for j in letters:
            fr = spans.get(j, [0]); C.append((min(fr) + max(fr) + 1) * 0.01)
        C = np.array(C); m_ = len(letters)
        for q, j in enumerate(letters):
            fr = spans.get(j, [])
            gop = float(np.mean([lp[t, tid[j]] for t in fr])) if fr else np.nan
            if fr:
                avg = lp[fr].astype(np.float32).mean(0).copy(); avg[0] = -1e9; avg[4] = -1e9
                am = ID2CH.get(int(avg.argmax()), "?")
            else: am = "?"
            lo = C[q] - 0.08 if q == 0 else max(C[q] - 0.08, (C[q - 1] + C[q]) / 2)
            hi = C[q] + 0.08 if q == m_ - 1 else min(C[q] + 0.08, (C[q] + C[q + 1]) / 2)
            if hi <= lo: hi = lo + 0.02
            ch = tch[j]; tc = (lo + hi) / 2; fi = int(round(tc * SR / HOP)); fi = min(max(fi, 3), T - 4)
            Pm = P[:, fi - 3:fi + 4].mean(1)
            band = (FREQS >= 1000) & (FREQS <= 11000)
            cen = float((FREQS[band] * Pm[band]).sum() / (Pm[band].sum() + EPS))
            tilt = float(10 * np.log10((Pm[FREQS > 4000].sum() + EPS) / (Pm[(FREQS < 4000) & (FREQS > 100)].sum() + EPS)))
            rec = dict(k=q, ch=ch, lo=lo, hi=hi, gop=gop, am=am, cen=cen, tilt=tilt, F1=np.nan, F2=np.nan)
            if ch in VOW:
                w = hi - lo; a_ = lo + 0.2 * w; b_ = hi - 0.2 * w
                prevf = q > 0 and tch[letters[q - 1]] in FRIC and letters[q - 1] == j - 1
                nextf = q < m_ - 1 and tch[letters[q + 1]] in FRIC and letters[q + 1] == j + 1
                if prevf: a_ = max(a_, lo + 0.03)
                if nextf: b_ = min(b_, hi - 0.03)
                f_a = int(math.ceil(a_ * SR / HOP)); f_b = int(math.floor(b_ * SR / HOP))
                for f in range(max(f_a, 0), min(f_b, T - 1) + 1):
                    if not sil[f]: vframes.append(f)
                if fm is not None:
                    try:
                        rec["F1"] = fm.get_value_at_time(1, tc); rec["F2"] = fm.get_value_at_time(2, tc)
                    except Exception: pass
            d["toks"].append(rec)
    vf = np.array(sorted(set(vframes)), int)
    d["n_vf"] = len(vf)
    if len(vf) >= 3:
        d["vowel_hf_ratio_db"] = float(np.median(10 * np.log10(PHF[vf] / PLF[vf])))
        Ph = P[HF][:, vf] + EPS
        d["vowel_hf_flat"] = float(np.median(np.exp(np.log(Ph).mean(0)) / Ph.mean(0)))
        if harr is not None:
            idx = np.clip(np.round((vf * HOP / SR - hx[0]) / (hx[1] - hx[0])).astype(int), 0, len(harr) - 1)
            hv = harr[idx]; hv = hv[hv > -100]
            d["hnr_db"] = float(np.median(hv)) if len(hv) else np.nan
        else: d["hnr_db"] = np.nan
    else:
        d["vowel_hf_ratio_db"] = d["vowel_hf_flat"] = d["hnr_db"] = np.nan
    # CER hazirlik
    tgt = target
    from rapidfuzz.distance import Levenshtein as Lv
    d["n_target"] = len(tgt)
    d["edits"] = Lv.distance(tgt, hyp) if len(tgt) else 0
    d["cer"] = d["edits"] / max(1, len(tgt))
    err = set()
    for op in Lv.editops(tgt, hyp):
        err.add(min(op.src_pos, max(len(tgt) - 1, 0)))
    d["err_pos"] = err
    d["hyp_ratio"] = len(hyp) / max(1, len(tgt))
    tw = tgt.split(); hw = hyp.split()
    d["lastword_miss"] = bool(tw and (not hw or Lv.normalized_distance(tw[-1], hw[-1]) > 0.6))
    d["n_letters"] = sum(1 for c in tgt if c != " ")
    return d

def dtw_path(a, b):
    import librosa
    for kw in (dict(global_constraints=True, band_rad=0.2), dict()):
        try:
            D, wp = librosa.sequence.dtw(X=a, Y=b, metric="euclidean", **kw)
            if np.isfinite(D[-1, -1]): return wp[::-1]
        except Exception: pass
    return None

def pair(ds, dr):
    o = {}
    # DTW
    wp = dtw_path(ds["mfcc"], dr["mfcc"])
    mf = melfb()[1]
    if wp is None:
        for k in ("mcd_dtw", "lsd_0_1k", "lsd_1_4k", "lsd_4_8k", "lsd_8_11k", "warp_dev", "f0_rmse_st", "f0_corr", "vuv_err"): o[k] = np.nan
    else:
        i, j = wp[:, 0], wp[:, 1]
        diff = ds["mfcc"][:, i] - dr["mfcc"][:, j]
        o["mcd_dtw"] = float(10 * math.sqrt(2) / math.log(10) * np.linalg.norm(diff, axis=0).mean())
        ld = ds["lmdb"][:, i] - dr["lmdb"][:, j]
        for nm, lo, hi in (("0_1k", 0, 1000), ("1_4k", 1000, 4000), ("4_8k", 4000, 8000), ("8_11k", 8000, 11100)):
            mk = (mf >= lo) & (mf < hi); o["lsd_" + nm] = float(np.sqrt((ld[mk] ** 2).mean()))
        o["warp_dev"] = float(np.mean(np.abs(i / max(1, len(ds["mfcc"][0]) - 1) - j / max(1, len(dr["mfcc"][0]) - 1))))
        fs = ds["f0"][ds["s0"] + i]; fr = dr["f0"][dr["s0"] + j]
        both = (fs > 0) & (fr > 0)
        o["vuv_err"] = float(((fs > 0) != (fr > 0)).mean())
        if both.sum() > 5:
            a = 12 * np.log2(fs[both]); b = 12 * np.log2(fr[both])
            o["f0_rmse_st"] = float(np.sqrt(np.mean((a - b) ** 2)))
            o["f0_corr"] = float(np.corrcoef(a, b)[0, 1]) if a.std() > 1e-6 and b.std() > 1e-6 else np.nan
        else: o["f0_rmse_st"] = o["f0_corr"] = np.nan
    o["dur_ratio"] = ds["dur_speech"] / dr["dur_speech"]
    o["rate_cps"] = ds["n_letters"] / ds["dur_speech"]
    for k in ("sil_hf_db", "hf_floor_db", "vowel_hf_ratio_db", "vowel_hf_flat", "hnr_db"):
        o["d_" + k] = ds[k] - dr[k]
        o[k] = ds[k]; o["r_" + k] = dr[k]
    o["d_pause_n"] = ds["pause_n"] - dr["pause_n"]; o["d_pause_total"] = ds["pause_total"] - dr["pause_total"]
    o["f0_std_st"] = ds["f0_std_st"]; o["f0_jump_rate"] = ds["f0_jump_rate"]
    o["cer_ctc"] = ds["cer"]; o["cer_ref"] = dr["cer"]; o["dcer_ctc"] = ds["cer"] - dr["cer"]
    o["edits"] = ds["edits"]; o["edits_ref"] = dr["edits"]; o["n_target"] = ds["n_target"]
    es = ds["err_pos"] - dr["err_pos"]; o["excess_err"] = len(es) / max(1, ds["n_target"])
    # token seviyesi
    ts, tr = ds["toks"], dr["toks"]; o["tok_ok"] = bool(ts) and bool(tr) and len(ts) == len(tr)
    rows = []; dg = []; dc = []
    if o["tok_ok"]:
        for a, b in zip(ts, tr):
            rows.append(dict(k=a["k"], ch=a["ch"], gop=a["gop"], gop_ref=b["gop"], am=a["am"], cen=a["cen"], cen_ref=b["cen"], tilt=a["tilt"],
                             tilt_ref=b["tilt"], F1=a["F1"], F2=a["F2"], F1r=b["F1"], F2r=b["F2"], dur=a["hi"] - a["lo"], dur_ref=b["hi"] - b["lo"]))
            if a["ch"] in TARGETS and np.isfinite(a["gop"]) and np.isfinite(b["gop"]): dg.append(a["gop"] - b["gop"])
            if a["ch"] in FRIC: dc.append(abs(a["cen"] - b["cen"]))
    o["dgop_target"] = float(np.mean(dg)) if dg else np.nan
    o["fric_dcentroid_hz"] = float(np.mean(dc)) if dc else np.nan
    o["toks"] = rows
    # arizalar
    o["f_nan"] = ds["nan_inf"]; o["f_clip"] = ds["clip"] > 0.001; o["f_dc"] = ds["dc"] > 0.01
    o["f_dur"] = not (0.70 <= o["dur_ratio"] <= 1.40)
    o["f_cutoff"] = bool(ds["cutoff_energy"] or ds["lastword_miss"])
    o["f_repeat"] = bool(ds["hyp_ratio"] > 1.3)
    o["f_gap"] = bool(ds["long_gap"]); o["f_cat"] = bool(ds["cer"] > 0.5)
    o["f_align"] = not ds["align_ok"]
    o["fail"] = bool(o["f_nan"] or o["f_clip"] or o["f_dc"] or o["f_dur"] or o["f_cutoff"] or o["f_repeat"] or o["f_gap"] or o["f_cat"])
    o["ltas"] = ds["ltas"]; o["ltas_ref"] = dr["ltas"]
    return o

# --------- calisan havuz yardimcilari ---------
_REF = None
def _init(ref_path):
    global _REF
    os.environ["OMP_NUM_THREADS"] = "1"
    _REF = pickle.load(open(ref_path, "rb")) if ref_path else None

def work_ref(a):
    uid, wav, lp, target = a
    x = load_wav(wav); d = analyze(x, lp, target); d["id"] = uid; return d

def work_pair(a):
    uid, wav, lp, target = a
    x = load_wav(wav); ds = analyze(x, lp, target)
    o = pair(ds, _REF[uid]); o["id"] = uid; o["hyp"] = ds["hyp"]; return o

def run_pool(fn, items, ref_path, procs=16):
    import multiprocessing as mp
    ctx = mp.get_context("spawn")
    with ctx.Pool(procs, initializer=_init, initargs=(ref_path,)) as pool:
        return pool.map(fn, items, chunksize=4)
