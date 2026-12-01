
# compare.py: bilesik skor, istatistik, kapilar, METRICS satiri
import os, sys, json, argparse
sys.path.insert(0, "/content/eval")
import numpy as np, pandas as pd
from scipy.stats import wilcoxon
EV = "/content/eval"; RES = f"{EV}/results"
TARGET_LET = list("sşçfhjzvaeıioöuüğ")
W = dict(a=0.30, b=0.30, c=0.15, d=0.10, e=0.05, f=0.10)
FAMS = dict(
 a=["x_N1", "x_N2", "x_N3", "x_N4", "x_N5"], b=["x_P2", "x_P3", "x_P4"],
 c=["x_S1", "x_S2a", "x_S2b", "x_S3"], d=["x_D1", "x_D3", "x_D4", "x_D6"], e=["x_E1"])

def add_x(pu):
    p = pu.copy()
    p["x_N1"] = p.d_sil_hf_db; p["x_N2"] = p.d_hf_floor_db; p["x_N3"] = p.d_vowel_hf_ratio_db; p["x_N4"] = p.d_vowel_hf_flat
    p["x_N5"] = -p.d_hnr_db
    p["x_P2"] = p.dcer_ctc; p["x_P3"] = p.excess_err; p["x_P4"] = -p.dgop_target
    p.loc[p.ref_bad, ["x_P2", "x_P3", "x_P4"]] = np.nan
    p["x_S1"] = p.mcd_dtw; p["x_S2a"] = p.lsd_4_8k; p["x_S2b"] = p.lsd_8_11k; p["x_S3"] = p.fric_dcentroid_hz
    p["x_D1"] = p.f0_rmse_st; p["x_D3"] = p.vuv_err; p["x_D4"] = np.abs(np.log(p.dur_ratio)); p["x_D6"] = p.d_pause_n.abs()
    p["x_E1"] = -p.spk_cos_ref
    return p

def freeze_scales(pu, path=f"{EV}/scales.json"):
    p = add_x(pu); sc = {}
    for fam, cols in FAMS.items():
        for c in cols:
            v = p[c].dropna().values
            med = float(np.median(v)); s = float((np.percentile(v, 75) - np.percentile(v, 25)) / 1.349)
            if s < 1e-6: s = float(v.std())
            if s < 1e-6: s = 1.0
            sc[c] = dict(med=med, s=s)
    json.dump(sc, open(path, "w"), indent=1); return sc

def composite(pu, sc):
    p = add_x(pu)
    for fam, cols in FAMS.items():
        Z = np.column_stack([np.clip((p[c] - sc[c]["med"]) / sc[c]["s"], -3, 3) for c in cols])
        p["F_" + fam] = np.where(np.isnan(Z).all(1), 0.0, np.nanmean(np.where(np.isnan(Z), np.nan, Z), 1)) if len(cols) else 0
    p["F_f"] = 3.0 * p.fail.astype(float)
    p["S"] = sum(W[f] * p["F_" + f] for f in W)
    p["K"] = 50 - 10 * p.S
    return p

def boot_mean(v, n=10000, seed=0):
    r = np.random.default_rng(seed); v = np.asarray(v, float); v = v[~np.isnan(v)]
    idx = r.integers(0, len(v), (n, len(v))); return v[idx].mean(1)

def corpus_cer(p):
    q = p[~p.ref_bad]; return q.edits.sum() / max(1, q.n_target.sum())

def letter_ler(pu, pc):
    ok = set(pu.id[~pu.ref_bad]); c = pc[pc.id.isin(ok)]
    out = {}
    for ch in TARGET_LET:
        g = c[c.ch == ch]; thr = np.nanpercentile(g.gop_ref, 5) if len(g) else np.nan
        out[ch] = dict(thr=float(thr), ler=float((g.gop < thr).mean()) if len(g) else np.nan, n=len(g))
    return out

def ler_counts(pu, pc, thr):
    ok = set(pu.id[~pu.ref_bad]); c = pc[pc.id.isin(ok)].copy(); c["low"] = c.gop < c.ch.map(lambda h: thr[h]["thr"] if h in thr else np.nan)
    return c.groupby(["id", "ch"]).low.agg(["sum", "count"]).reset_index()

def dprime(a, b):
    a = np.asarray(a)[~np.isnan(a)]; b = np.asarray(b)[~np.isnan(b)]
    if len(a) < 5 or len(b) < 5: return np.nan
    return abs(a.mean() - b.mean()) / np.sqrt((a.var() + b.var()) / 2 + 1e-9)

def corpus_diag(pu, pc):
    d = {}
    ks = [k for k in range(20) if 1000 * 2 ** ((k - 9) / 3) >= 5000]
    diff = np.column_stack([pu[f"ltas_{k}"] - pu[f"ltasr_{k}"] for k in ks]); d["ltas_hf_excess_db"] = float(np.nanmean(diff))
    d["ltas_hf_abs_db"] = float(np.nanmean(np.abs(np.nanmean(diff, 0))))
    s = pc[pc.ch == "s"]; sh = pc[pc.ch == "ş"]
    ds, dr = dprime(s.cen, sh.cen), dprime(s.cen_ref, sh.cen_ref); d["sib_sep"] = float(ds / dr) if dr and not np.isnan(dr) else np.nan
    for a, b in (("ı", "i"), ("o", "ö"), ("u", "ü")):
        x, y = pc[pc.ch == a], pc[pc.ch == b]; ds, dr = dprime(x.F2, y.F2), dprime(x.F2r, y.F2r); d[f"f2sep_{a}{b}"] = float(ds / dr) if dr and not np.isnan(dr) else np.nan
    g = pc.sort_values(["id", "k"]); g["pdur"] = g.groupby("id").dur.shift(1); g["pdurr"] = g.groupby("id").dur_ref.shift(1)
    gg = g[g.ch == "ğ"]; d["gh_len"] = float(np.nanmedian((gg.dur + gg.pdur) / (gg.dur_ref + gg.pdurr))) if len(gg) else np.nan
    conf = pc[(pc.am != pc.ch) & (pc.am != "?")]
    top = conf.groupby(["ch", "am"]).size().sort_values(ascending=False).head(8)
    d["confusions"] = {f"{a}->{b}": int(n) for (a, b), n in top.items()}
    return d

def summarize(label, p, pc, sc):
    boot = boot_mean(p.K); out = dict(label=label, n=len(p), KALITE=float(p.K.mean()), K_lo=float(np.percentile(boot, 2.5)), K_hi=float(np.percentile(boot, 97.5)))
    for f in "abcdef": out["F_" + f] = float(p["F_" + f].mean())
    out["cer_ctc"] = float(corpus_cer(p)); q = p[~p.ref_bad]; out["cer_ref"] = float(q.edits_ref.sum() / max(1, q.n_target.sum()))
    out["n_ref_bad"] = int(p.ref_bad.sum()); out["fail_rate"] = float(p.fail.mean())
    for k in ("sil_hf_db", "hf_floor_db", "vowel_hf_ratio_db", "hnr_db"): out[k] = float(p[k].mean()); out["d_" + k] = float(p["d_" + k].mean())
    for k in ("mcd_dtw", "lsd_4_8k", "lsd_8_11k", "f0_rmse_st", "f0_corr", "spk_cos_ref", "spk_cos_centroid", "warp_dev"): out[k] = float(p[k].mean())
    out["dur_ratio_med"] = float(p.dur_ratio.median())
    lr = letter_ler(p, pc); out["ler"] = {k: v["ler"] for k, v in lr.items()}; out["ler_thr"] = {k: v["thr"] for k, v in lr.items()}
    out["worst_letter"] = max((k for k in lr if k in "sşçfhjzvğıöü"), key=lambda k: lr[k]["ler"] if lr[k]["ler"] == lr[k]["ler"] else -1)
    out["flags"] = {c: int(p[c].sum()) for c in p.columns if c.startswith("f_") and c != "F_f"}
    out.update(corpus_diag(p, pc))
    return out

def paired(pc_, pch_, pb, pbh, champ_sum, thr, n=10000):
    """aday (pc_) ile sampiyon (pb) esli karsilastirma. K farki: + = aday daha iyi."""
    ids = sorted(set(pc_.id) & set(pb.id)); a = pc_.set_index("id").loc[ids]; b = pb.set_index("id").loc[ids]
    dK = (a.K - b.K).values; bm = boot_mean(dK, n)
    try: pw = float(wilcoxon(dK).pvalue)
    except Exception: pw = np.nan
    r = {"dK": float(dK.mean()), "dK_lo": float(np.percentile(bm, 2.5)), "dK_hi": float(np.percentile(bm, 97.5)), "win": float((dK > 0).mean()), "wilcoxon_p": pw, "n_pair": len(ids)}
    # CER farki (esli bootstrap, cumleler yeniden orneklenir)
    ok = ~(a.ref_bad.values | b.ref_bad.values); ea, eb, nt = a.edits.values[ok], b.edits.values[ok], a.n_target.values[ok]
    rg = np.random.default_rng(1); idx = rg.integers(0, len(ea), (n, len(ea)))
    dc = 100 * (ea[idx].sum(1) - eb[idx].sum(1)) / nt[idx].sum(1); r["dCER_pp"] = float(100 * (ea.sum() - eb.sum()) / nt.sum()); r["dCER_lo"] = float(np.percentile(dc, 2.5)); r["dCER_hi"] = float(np.percentile(dc, 97.5))
    # harf kapisi (G3)
    ca = ler_counts(a.reset_index(), pch_[pch_.id.isin(ids)], thr); cb = ler_counts(b.reset_index(), pbh[pbh.id.isin(ids)], thr)
    bad = []
    for ch in "sşçfhjzvğıöü":
        xa = ca[ca.ch == ch].set_index("id"); xb = cb[cb.ch == ch].set_index("id"); u = sorted(set(xa.index) & set(xb.index))
        if len(u) < 5: continue
        la, na, lb, nb = xa.loc[u, "sum"].values, xa.loc[u, "count"].values, xb.loc[u, "sum"].values, xb.loc[u, "count"].values
        ix = rg.integers(0, len(u), (2000, len(u)))
        dd = 100 * (la[ix].sum(1) / na[ix].sum(1) - lb[ix].sum(1) / nb[ix].sum(1)); dpt = 100 * (la.sum() / na.sum() - lb.sum() / nb.sum())
        if np.percentile(dd, 2.5) > 0 and dpt > 2: bad.append(f"{ch}:+{dpt:.1f}pp")
    r["bad_letters"] = bad
    return r

def gates(csum, champ_sum, pr):
    g = {}
    g["G1_ariza"] = csum["fail_rate"] <= 0.02 and csum["fail_rate"] <= champ_sum["fail_rate"] + 0.01
    g["G2_soylenis"] = pr["dCER_hi"] <= 0.3
    g["G3_harf"] = len(pr["bad_letters"]) == 0
    g["G4_konusmaci"] = csum["spk_cos_centroid"] >= champ_sum["spk_cos_centroid"] - 0.01
    g["G5_sure"] = 0.93 <= csum["dur_ratio_med"] <= 1.07
    return g

def aa_delta(pa, pb):
    ids = sorted(set(pa.id) & set(pb.id)); d = (pa.set_index("id").loc[ids].K - pb.set_index("id").loc[ids].K).values
    bm = boot_mean(d); return dict(aa_mean=float(d.mean()), delta_min=float(np.percentile(np.abs(bm), 97.5)), aa_sd_utt=float(d.std()), aa_se=float(d.std() / np.sqrt(len(d))))

def load(label, tag):
    return (pd.read_parquet(f"{RES}/{label}_{tag}.per_utt.parquet"), pd.read_parquet(f"{RES}/{label}_{tag}.per_char.parquet"))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--label"); ap.add_argument("--set", default="train_ref"); ap.add_argument("--champ", default="m2000")
    ap.add_argument("--champ_set", default="train_ref"); a = ap.parse_args()
    sc = json.load(open(f"{EV}/scales.json"))
    pu, pc = load(a.label, a.set); p = composite(pu, sc); res = summarize(a.label, p, pc, sc); res["set"] = a.set
    aa = json.load(open(f"{EV}/results/aa.json")) if os.path.exists(f"{EV}/results/aa.json") else {}
    line = ""
    cp = f"{RES}/{a.champ}_{a.champ_set}.per_utt.parquet"
    if a.label != a.champ and os.path.exists(cp):
        pb, pbc = load(a.champ, a.champ_set); pb = composite(pb, sc); ids = set(p.id)
        pb_ = pb[pb.id.isin(ids)]; csum = summarize(a.champ, pb_, pbc[pbc.id.isin(ids)], sc)
        pr = paired(p, pc, pb_, pbc, csum, csum["ler_thr_dict"] if "ler_thr_dict" in csum else letter_ler(pb_, pbc[pbc.id.isin(ids)]))
        g = gates(res, csum, pr); res["vs_champ"] = dict(champ=a.champ, **pr); res["gates"] = g
        dmin = aa.get("delta_min"); real = pr["dK_lo"] > 0 and (dmin is None or abs(pr["dK"]) > dmin) and pr["win"] > 0.55
        res["real_diff"] = bool(real); res["gate_pass"] = bool(all(g.values()))
        res["decision"] = "tam moda aday" if (real and all(g.values())) else ("ayirt edilemez" if pr["dK_lo"] <= 0 <= pr["dK_hi"] else ("kotu" if pr["dK_hi"] < 0 else "kapi/esik tutmadi"))
        line = f"{a.label} | KALITE {res['KALITE']:.1f} [{res['K_lo']:.1f}-{res['K_hi']:.1f}] | {a.champ}'e gore {pr['dK']:+.2f} [{pr['dK_lo']:+.2f},{pr['dK_hi']:+.2f}], kazanma %{100*pr['win']:.0f}, p={pr['wilcoxon_p']:.3g}"
        line += f" | KAPI: {'gecti' if res['gate_pass'] else 'TUTMADI ' + ','.join(k for k, v in g.items() if not v) + (' ' + ','.join(pr['bad_letters']) if pr['bad_letters'] else '')} | KARAR: {res['decision']}"
    else:
        line = f"{a.label} | KALITE {res['KALITE']:.1f} [{res['K_lo']:.1f}-{res['K_hi']:.1f}] (sampiyon yok/aynisi)"
    line += f"\n   cizirti d_sil_hf {res['d_sil_hf_db']:+.1f} dB, d_vowel_hf {res['d_vowel_hf_ratio_db']:+.1f} dB | CER %{100*res['cer_ctc']:.2f} (ref %{100*res['cer_ref']:.2f}) | en kotu harf {res['worst_letter']} ler %{100*res['ler'][res['worst_letter']]:.1f} | MCD {res['mcd_dtw']:.2f} | konusmaci {res['spk_cos_centroid']:.3f} | ariza %{100*res['fail_rate']:.1f}"
    res["summary_line"] = line
    json.dump(res, open(f"{RES}/{a.label}.json", "w"), indent=1, default=lambda o: None if o != o else str(o))
    p.to_parquet(f"{RES}/{a.label}_{a.set}.scored.parquet")
    keys = ["label", "set", "n", "KALITE", "K_lo", "K_hi"] + [f"F_{f}" for f in "abcdef"] + ["d_sil_hf_db", "d_vowel_hf_ratio_db", "ltas_hf_excess_db", "d_hnr_db", "cer_ctc", "cer_ref", "mcd_dtw", "lsd_4_8k", "f0_rmse_st", "dur_ratio_med", "spk_cos_centroid", "fail_rate", "sib_sep", "gh_len"]
    row = {k: res.get(k) for k in keys}; row.update({f"ler_{k}": v for k, v in res["ler"].items()})
    if "vs_champ" in res: row.update(d_vs_champ=res["vs_champ"]["dK"], d_ci_lo=res["vs_champ"]["dK_lo"], d_ci_hi=res["vs_champ"]["dK_hi"], wilcoxon_p=res["vs_champ"]["wilcoxon_p"], win_rate=res["vs_champ"]["win"], gate_pass=res["gate_pass"], decision=res["decision"])
    mp = f"{RES}/METRICS.csv"; row_df = pd.DataFrame([row])
    if os.path.exists(mp):
        old = pd.read_csv(mp); old = old[~((old.label == a.label) & (old.set == a.set))]; row_df = pd.concat([old, row_df], ignore_index=True)
    row_df.to_csv(mp, index=False)
    print(line)
    print("METRICS " + json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items() if k in ("label", "set", "KALITE", "K_lo", "K_hi", "cer_ctc", "mcd_dtw", "fail_rate", "d_vs_champ", "decision")}, ensure_ascii=False))
