
import sys, random, json
sys.path.insert(0, "/content/eval")
import numpy as np, pandas as pd
from evalib import norm_text, has_digit_or_abbr, TARGETS, FRIC
SEED = 1234
rows = []
for ln in open("/content/dataset/metadata.csv", encoding="utf-8"):
    ln = ln.rstrip("\n")
    if "|" not in ln: continue
    f, t = ln.split("|", 1); rows.append((f.replace(".wav", ""), t))
df = pd.DataFrame(rows, columns=["id", "text"])
df["norm"] = df.text.map(norm_text); df["n"] = df.norm.str.len()
L = df.norm.str.replace(" ", "").str.len().clip(lower=1)
df["fric_frac"] = df.norm.map(lambda s: sum(c in FRIC for c in s)) / L
df["tr_frac"] = df.norm.map(lambda s: sum(c in "ğıöü" for c in s)) / L
df["digit"] = df.text.map(has_digit_or_abbr)
q_fric = df.fric_frac.quantile(0.75); q_tr = df.tr_frac.quantile(0.75)
masks = {
 "fric": df.fric_frac >= q_fric, "tr": df.tr_frac >= q_tr, "short": df.n < 40, "long": df.n > 120,
 "quest": df.text.str.strip().str[-1].isin(["?", "!"]), "digit": df.digit}
quota = {"fric": 125, "tr": 75, "short": 50, "long": 75, "quest": 50, "digit": 25}
rng = random.Random(SEED)
chosen = {}
for s, q in quota.items():
    cand = [i for i in df.index[masks[s]] if i not in chosen]; rng.shuffle(cand)
    for i in cand[:q]: chosen[i] = s
rest = [i for i in df.index if i not in chosen]; rng.shuffle(rest)
while len(chosen) < 500: chosen[rest.pop()] = "rand"
# harf kapsami >=150 ornek: eksik harfi iceren cumleler 'rand' yerine
def counts():
    c = {h: 0 for h in TARGETS}
    for i in chosen:
        for ch in df.norm[i]:
            if ch in c: c[ch] += 1
    return c
added = []
for h in TARGETS:
    while counts()[h] < 150:
        cand = [i for i in df.index if i not in chosen and h in df.norm[i]]; rng.shuffle(cand)
        victims = [i for i, s in chosen.items() if s == "rand"]
        if not cand or not victims: break
        del chosen[victims[0]]; chosen[cand[0]] = "cov_" + h; added.append((h, int(cand[0])))
sel = df.loc[sorted(chosen)].copy(); sel["stratum"] = [chosen[i] for i in sel.index]
sel["target"] = sel.norm
import os; os.makedirs("/content/eval/sets", exist_ok=True)
sel.to_csv("/content/eval/sets/train_ref.csv", index=False)
fast = sel.groupby("stratum", group_keys=False).apply(lambda g: g.sample(frac=0.2, random_state=SEED))
fast.to_csv("/content/eval/sets/fast.csv", index=False)
sel[~sel.id.isin(fast.id)].to_csv("/content/eval/sets/confirm.csv", index=False)
# konusmaci centroid icin 500 ek referans (train_ref disinda)
others = df[~df.id.isin(sel.id)].sample(n=500, random_state=SEED); others.to_csv("/content/eval/sets/spk_extra.csv", index=False)
print("train_ref", len(sel), "fast", len(fast), "confirm", len(sel) - len(fast))
print(sel.stratum.value_counts().to_dict()); print("kapsam eklemeleri", added)
print("harf ornek sayilari", counts()); print("digit cumle", int(sel.digit.sum()))
