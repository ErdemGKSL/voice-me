
# validate_metrics.py: referansa bozma uygular, olcutlerin beklenen yonde degistigini gosterir
import os, sys, shutil
os.environ["CUDA_VISIBLE_DEVICES"] = ""
sys.path.insert(0, "/content/eval")
import numpy as np, pandas as pd, soundfile as sf, librosa
from scipy.signal import butter, sosfiltfilt
import evalib as E, score as S, compare as C
EV = "/content/eval"
df = pd.read_csv(f"{EV}/sets/fast.csv", dtype={"id": str})
rng = np.random.default_rng(0)
def bp_noise(n, lo, hi):
    w = rng.standard_normal(n); y = sosfiltfilt(butter(6, [lo, hi], "bandpass", fs=E.SR, output="sos"), w); return y / y.std()
def make(name, f):
    d = f"{EV}/out/pert_{name}/fast"; os.makedirs(d, exist_ok=True)
    for i in df.id:
        x = E.load_wav(f"{S.REFWAV}/{i}.wav"); y = f(x); sf.write(f"{d}/{i}.wav", np.clip(y, -1, 1), E.SR, subtype="PCM_16")
srms = lambda x: np.sqrt(np.mean(x ** 2))
P = {"ctrl": lambda x: x,
     "n50": lambda x: x + srms(x) * 10 ** (-50 / 20) * bp_noise(len(x), 5000, 10000),
     "n40": lambda x: x + srms(x) * 10 ** (-40 / 20) * bp_noise(len(x), 5000, 10000),
     "n30": lambda x: x + srms(x) * 10 ** (-30 / 20) * bp_noise(len(x), 5000, 10000),
     "lp4k": lambda x: sosfiltfilt(butter(8, 4000, "low", fs=E.SR, output="sos"), x),
     "str10": lambda x: librosa.effects.time_stretch(x, rate=1 / 1.1)}
if __name__ == "__main__":
    sel = sys.argv[1:] or list(P)
    for k in sel:
        make(k, P[k]); S.score("pert_" + k, f"{EV}/out/pert_{k}/fast", f"{EV}/sets/fast.csv")
    rows = []
    for k in P:
        fn = f"{EV}/results/pert_{k}_fast.per_utt.parquet"
        if not os.path.exists(fn): continue
        p = C.add_x(pd.read_parquet(fn))
        rows.append(dict(pert=k, N1_sil_hf=p.d_sil_hf_db.mean(), N2_floor=p.d_hf_floor_db.mean(), N3_vow_hf=p.d_vowel_hf_ratio_db.mean(), N4_flat=p.d_vowel_hf_flat.mean(), N5_hnr=p.d_hnr_db.mean(),
                         dCER_pp=100 * p.dcer_ctc.mean(), exc_err=p.excess_err.mean(), dgop=p.dgop_target.mean(), MCD=p.mcd_dtw.mean(), lsd48=p.lsd_4_8k.mean(), lsd811=p.lsd_8_11k.mean(),
                         fric_dcen=p.fric_dcentroid_hz.mean(), dur_ratio=p.dur_ratio.mean(), f0rmse=p.f0_rmse_st.mean(), vuv=p.vuv_err.mean(), spk=p.spk_cos_ref.mean(), fail=p.fail.mean(), warp=p.warp_dev.mean()))
    t = pd.DataFrame(rows).set_index("pert").round(3); pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
    print(t.T.to_string()); t.to_csv(f"{EV}/results/validate_perturb.csv")
