# TTS degerlendirme araci: kullanim

Kod Colab'da `/content/eval/` altinda, kopyasi `scratchpad/eval/code/`. Eğitime dokunmaz: CPU, `CUDA_VISIBLE_DEVICES=""`, `nice -n 19`, `taskset -c 32-47` (16 cekirdek; egitim cekirdekleri 0-31 gorunuyor), ayri venv `/content/evalenv` (sistem paketleri `sys_dist.pth` ile gorunur).

## Her 50 epoch icin tek komut

```
bash /content/eval/run_eval.sh <m.onnx yolu> <etiket> [fast|full]
# ornek (sample.sh calistiktan sonra):
bash /content/eval/run_eval.sh /content/sample/m.onnx m2050 fast
```

- `fast` (varsayilan): 100 cumle (`sets/fast.csv`, TRAIN_REF'in tabakali alt kumesi), ~1 dk (kol saati ~52 sn, ~11 CPU-dk).
- `full`: 500 cumle (`sets/train_ref.csv`), ~4-5 dk.
- Onceki 50-epoch modelini, mevcut sampiyon `m2000`'e karsi esli karsilastirir (`CHAMP=m2050 bash run_eval.sh ...` ile baska sampiyon).
- Cikti: `results/<etiket>.json` (tum olcutler, esli istatistik, kapilar, karar), `results/<etiket>_<kume>.per_utt.parquet` / `.per_char.parquet` / `.scored.parquet`, `results/METRICS.csv` (her etiket+kume bir satir), terminale tek satir ozet + `METRICS {...}` satiri.
- Ornek cikti: `t_m2000 | KALITE 47.7 [46.9-48.5] | m2000'e gore +0.05 [-0.76,+0.86], kazanma %51, p=0.967 | KAPI: gecti | KARAR: ayirt edilemez`.
- onnx config'i `/content/eval/m.onnx.json` (m2000 ile ayni; noise_scale 0.667, length_scale 1.0, noise_w 0.8). Config degisirse bu dosyayi guncelle.
- Eksik durumda (champion `results/m2000_train_ref.per_utt.parquet`) silinmemeli; `fast` modda sampiyonun ayni 100 cumlesi esle alinir.

## Sabitler (degistirme)

- Capa model: **m1200** (500 cumle, tek sentez). `scales.json` (her olcut icin medyan ve IQR/1.349) m1200 uzerinde bir kez donduruldu: `/content/eval/scales.json`. z = clip((x - med)/s, -3, 3). KALITE = 50 - 10 S (S = aile agirliklariyla ortalama z). m1200'un ortalama KALITE'si 48.1 (ortalama/medyan farki; z kirpma nedeniyle 50 degil).
- Kumeler tohum 1234: `sets/train_ref.csv` (500), `fast.csv` (100), `confirm.csv` (400), `spk_extra.csv` (500 ek referans, konusmaci centroid'i icin). HELDOUT YOK (asagida).
- Referans onbellegi: `cache/ref_analysis.pkl`, `cache/ref_logp.pkl`, `cache/ref_emb.npz`. `score.py --ref` ile yenilenir (yalnizca olcut kodu degisirse; degisirse `scales.json` ve tum modeller yeniden skorlanmali).
- CTC modeli: `mpoyraz/wav2vec2-xls-r-300m-cv7-turkish` (HF erisimi var, 38 harflik Turkce sozluk; 22050->16k; acgozlu cozum, dil modeli yok). Zorlamali hizalama: kendi numpy Viterbi'm (torchaudio forced_align gerekmedi).
- Karar kurali: gercek fark = GA alt siniri > 0 ve |fark| > delta_min (A/A: **0.41 KALITE**, `results/aa.json`) ve kazanma > %55. Kapilar G1-G5 (G6 yok, HELDOUT yok).

## Yeniden uretme (sifirdan)

`setup.sh` (uv ile venv paketleri; `uv pip install --no-deps` kullanildi), `make_sets.py`, `score.py --ref`, `synth_many.py`, `score.py`, `compare.py`, `validate_metrics.py`, `make_results.py`.

## Bilinen eksikler

- Whisper (P7) kurulu degil (`faster-whisper` icin `av` eksik); yalnizca CTC. `cer_whisper` ve `wer_whisper` yok.
- HELDOUT (200) yok: egitim `random_split` kullaniyor ve tohum kaydedilmemis; hangi cumlelerin dogrulamada kaldigi geri kazanilamaz. G6 uygulanmiyor.
- Rakam/kisaltma stratumu bos: metadata.csv'de rakam/kisaltma yok.
- `cutoff` bayragi referansta bile %5 tetikliyor (referans wav'lar sondan sikica kirpilmis); sentez icin anlamli ama mutlak degil.
- MCD mutlak degeri (~32) literaturle kiyaslanmaz (power-log mel, DCT); yalnizca goreli.
- Epoch yumusatma, grafikler ve `select.py` (LEADERBOARD) yazilmadi; `METRICS.csv` epoch'a gore sirali okunabilir.
