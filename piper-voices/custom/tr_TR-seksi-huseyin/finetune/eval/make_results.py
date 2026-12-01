
# make_results.py: ilk karsilastirma (m1200/m1600/m2000 + A/A), scales.json dondurur, RESULTS.md uretir
import os, sys, json
sys.path.insert(0, "/content/eval")
import numpy as np, pandas as pd
import compare as C
EV = "/content/eval"; RES = f"{EV}/results"; TAG = "train_ref"
labels = ["m1200", "m1600", "m2000"]
raw = {l: C.load(l, TAG) for l in labels + ["m2000b"]}
if not os.path.exists(f"{EV}/scales.json"): C.freeze_scales(raw["m1200"][0]); print("scales.json donduruldu (capa m1200)")
sc = json.load(open(f"{EV}/scales.json"))
P = {l: C.composite(raw[l][0], sc) for l in raw}
S = {l: C.summarize(l, P[l], raw[l][1], sc) for l in raw}
aa = C.aa_delta(P["m2000b"], P["m2000"]); json.dump(aa, open(f"{RES}/aa.json", "w"), indent=1)
thr = C.letter_ler(P["m1200"], raw["m1200"][1])
def pr(a, b): return C.paired(P[a], raw[a][1], P[b], raw[b][1], S[b], C.letter_ler(P[b], raw[b][1]))
cmp_ = {"m1600 vs m1200": pr("m1600", "m1200"), "m2000 vs m1600": pr("m2000", "m1600"), "m2000 vs m1200": pr("m2000", "m1200"), "m2000b vs m2000 (A/A)": pr("m2000b", "m2000")}
json.dump({"S": S, "cmp": cmp_, "aa": aa}, open(f"{RES}/first_run.json", "w"), indent=1, default=lambda o: None if o != o else str(o))
f = lambda v, n=2: f"{v:.{n}f}"
L = ["# TTS degerlendirme: ilk karsilastirma (500 cumle, TRAIN_REF, tek sentez, CTC-only)\n",
     "KALITE = 50 - 10*S (capa m1200 = ~50, yuksek = iyi). GA = %95 bootstrap (10 000, cumle bazli).\n",
     "| model | KALITE [GA] | F_cizirti | F_soyleniş | F_spektral | F_prozodi | F_konusmaci | F_ariza | CER% (ref) | MCD | cizirti d_sil_hf dB | d_vowel_hf dB | d_HNR dB | spk_cos | ariza% |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
for l in labels + ["m2000b"]:
    s = S[l]; L.append(f"| {l} | {f(s['KALITE'],2)} [{f(s['K_lo'],2)}, {f(s['K_hi'],2)}] | " + " | ".join(f(s["F_" + k], 2) for k in "abcdef") + f" | {f(100*s['cer_ctc'])} ({f(100*s['cer_ref'])}) | {f(s['mcd_dtw'])} | {f(s['d_sil_hf_db'])} | {f(s['d_vowel_hf_ratio_db'])} | {f(s['d_hnr_db'])} | {f(s['spk_cos_centroid'],3)} | {f(100*s['fail_rate'],1)} |")
L += ["\n(m2000b = m2000'in ikinci bagimsiz sentezi; A/A icindir.)\n", "## Esli karsilastirma (aday - taban; + = aday daha iyi KALITE)\n", "| karsilastirma | dKALITE [GA] | kazanma | Wilcoxon p | dCER pp [GA] | harf kapisi (kotulesen) |", "|---|---|---|---|---|---|"]
for k, r in cmp_.items():
    L.append(f"| {k} | {r['dK']:+.2f} [{r['dK_lo']:+.2f}, {r['dK_hi']:+.2f}] | %{100*r['win']:.0f} | {r['wilcoxon_p']:.3g} | {r['dCER_pp']:+.2f} [{r['dCER_lo']:+.2f}, {r['dCER_hi']:+.2f}] | {', '.join(r['bad_letters']) or '-'} |")
L += [f"\n## Olcum gurultusu (A/A: m2000 iki bagimsiz sentez)\n", f"- ortalama fark (m2000b - m2000): {aa['aa_mean']:+.3f} KALITE, delta_min (|fark| bootstrap 97.5. yuzdelik): {aa['delta_min']:.3f}, cumle bazli SD: {aa['aa_sd_utt']:.2f}, SE: {aa['aa_se']:.3f}\n"]
L += ["\n## Harf duzeyi ler (%, esik = referansin kendi 5. yuzdeligi => ref = %5)\n", "| harf | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
for ch in "sşçfhjzvğıöüaeio":
    L.append(f"| {ch} | " + " | ".join(f"{100*S[l]['ler'][ch]:.1f}" for l in labels) + " |")
L += ["\n## Tani (kulliyat duzeyi)\n", "| model | LTAS 5-10k fark dB | sib_sep (s/ş d' orani) | gh_len | f2sep ı-i | o-ö | u-ü | en kotu harf | bayraklar |", "|---|---|---|---|---|---|---|---|---|"]
for l in labels:
    s = S[l]; L.append(f"| {l} | {f(s['ltas_hf_excess_db'])} | {f(s['sib_sep'])} | {f(s['gh_len'],3)} | {f(s['f2sep_ıi'])} | {f(s['f2sep_oö'])} | {f(s['f2sep_uü'])} | {s['worst_letter']} | {s['flags']} |")
L += ["\n## Sik karisiklik (harf -> algilanan)\n"] + [f"- {l}: {S[l]['confusions']}" for l in labels]
open(f"{RES}/RESULTS_body.md", "w").write("\n".join(L)); print("\n".join(L))
