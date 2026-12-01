# Fine-tuning "Yakışıklı Hüseyin" (tr_TR-seksi-huseyin)

Everything needed to continue or fine-tune this voice with Piper, except the
training audio (5 GB; see "Data").

## Contents

| File | What it is |
|---|---|
| `finetune.ckpt.part00`, `finetune.ckpt.part01` | Training checkpoint of **epoch 2400** (the same epoch as `../model.onnx`). Generator and discriminator weights (70.4 M parameters) stored as fp16; optimizer and scheduler states are dropped. Split in two so each file is under GitHub's 100 MB limit. |
| `Piper_Train_Dizge.ipynb` | The Colab notebook used for training (Piper medium, DizgeBERT phonemes, patched Piper). Cell 6 has `PRETRAINED_CHECKPOINT`. |
| `dizge_phonemizer.py` | Python port of voice-me's Turkish phonemizer (needs `../../../g2p/tr-dizge/model.onnx` and `vocab.json`). |
| `../config.json` | Voice config (`phoneme_type: "dizge"`, 22050 Hz, medium). |
| `metadata.csv` | The 24,983 training sentences (`id.wav\|text`). |
| `eval/` | The evaluation tooling (quality score, hiss and letter metrics) used to compare epochs; see `eval/README.md`. |
| `SHA256SUMS` | Checksums of the files here. |

## Reassemble the checkpoint

```
cat finetune.ckpt.part00 finetune.ckpt.part01 > finetune.ckpt
sha256sum finetune.ckpt   # 7cf9155dec1f8878a7f03df5912b11fe1185e7ace2276a47f17b0210027c88bb
```

## Fine-tune

1. Open `Piper_Train_Dizge.ipynb` in Colab (a GPU with 24 GB or more is
   comfortable; T4 needs a smaller `BATCH_SIZE`).
2. Put your own dataset in place (`metadata.csv` plus `wavs/`), or the zip the
   notebook asks for.
3. In cell 6 set `PRETRAINED_CHECKPOINT` to the path of `finetune.ckpt`,
   keep `QUALITY = "medium"` (the architecture must match), prefer
   `PRECISION = "32"` (more stable for fine-tuning).
   The notebook then starts Piper with
   `--model.init_from_checkpoint finetune.ckpt`, which loads the weights only,
   so the epoch counter and optimizers start fresh.
4. Cell 7 exports `model.onnx` and `model.onnx.json` for voice-me.

The weights are stored in fp16 and are cast to fp32 on load (largest
difference from the original fp32 checkpoint: 0.0034). Loading was checked with
Piper's `VitsModel.load_from_checkpoint`; a full fine-tuning run from this file
has not been done. The original fp32 checkpoint with optimizer state (846 MB)
is `v1_epoch=2399-step=777600.ckpt` in the project's Google Drive folder
`dizge-checkpoints/ckpt/`, together with the final `v1_epoch=2499` one.

## Data

The training audio is about 25,000 synthetic Higgs TTS clips (5 GB as wav,
`higgs-erkek-25k.zip` in the same Drive folder). It is not in this repository.
`metadata.csv` here lists the exact sentences, so the clips can be regenerated
with the same TTS if the zip is unavailable.

## Training facts

Piper medium, batch 152, fp16-mixed, 2500 epochs, about 205 s per epoch on a
97 GB GPU, final validation loss about 26. Epochs 1200 to 2500 are
statistically indistinguishable in quality (score 47.9 to 48.1 against the
evaluation anchor); epoch 2400 was exported as the voice.
