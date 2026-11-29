# voice-me-recorder

A second executable (`voice-me-recorder`) that records a training dataset for a Piper voice and exports it as a zip the Colab notebook [`notebooks/Piper_Train_Dizge.ipynb`](../../notebooks/Piper_Train_Dizge.ipynb) trains from.

It is the desktop twin of the Android recorder (`android-recorder/`): the same audio processing and the same zips, so a session moves freely between phones and PCs. The phone app's `sentences.csv` still holds the earlier list; until it is regenerated (the `dump_bundled_order` command in its README), sentences `00001`–`04999` read differently on the two apps. It runs on Linux (X11 and Wayland), Windows and macOS.

```text
cargo run --release --manifest-path crates/voice-me-recorder/Cargo.toml -- [--dir <folder>] [--sentences <id|text csv>] [--import <zip>]
```

The UI is GPUI Kit's components on **gpui-fast** (longbridge's GPUI with faster rendering and layout), selected with gpui-kit 0.11's `gpui-fast` feature. gpui-fast's GPUI 0.3.14 crates cannot share one `Cargo.lock` with the GPUI 0.3.6 the main app's gpui-kit 0.6 locks (Cargo allows one 0.3.x per lockfile), so this crate is **its own workspace**: the root `Cargo.toml` excludes it, and it has its own `Cargo.lock`, `target/` and the same fat-LTO release profile. Use `--manifest-path` (or `cd` here) for `cargo build`, `check` and `test`.

- The prompts are **embedded in the binary**: 20 000 Turkish sentences (`assets/sentences-tr-20000.csv`; ids `00001`–`04999` are the 4 999 hand-picked diverse sentences of `notebooks/colab/diverse/divers.txt`, `05000`–`20000` the templated ones) plus 248 short phrases, questions and exclamations (`assets/sentences-tr-short.csv`). `--sentences <csv>` replaces them.
- They are shown in **coverage order**, not list order: the sentence adding the most unseen words and letter pairs comes first, so the first 1 000–2 000 takes cover the most language (the 20 000 lines come from templates and share only ~540 distinct words). One short line follows every three long ones, so short utterances, questions and exclamations are in the first takes. The order is deterministic; recordings are keyed by sentence id, so it never loses work.
- Recordings are saved to `Documents/voice-me-recordings/wavs/<id>.wav` the moment a take stops, so closing the window loses nothing.
- **Eğitim zip'i…** → a save dialog suggesting `voice-me-dataset-<speaker>-<n>.zip` in `exports/` (`metadata.csv`, `wavs/`, `manifest.json`), what the notebook reads. Any folder works, a synced Drive/OneDrive one too; where the system has no save dialog (Linux without an XDG portal) it goes straight to `exports/`.
- **Yedekle (devam için)…** → `voice-me-backup-<speaker>-<n>.zip`: the same files plus `resume.json`. On another PC, **İçe aktar** (or `--import`) merges it — recordings already on that PC are never overwritten — and the recorder continues from the sentence (by id) where the backup stopped. The notebook accepts either zip.

A take is processed off the UI thread, so the window never stalls. Keys: `Space` record / stop, `P` play, `←` `→` previous / next, `Enter` next sentence without a take, `Delete` remove the take.

## Audio quality

The training clips are 22 050 Hz mono 16-bit (Piper "medium"). To keep the dataset clean:

- the microphone is opened at the highest rate it offers up to 48 kHz (float preferred), and a warning appears if it only gives < 44.1 kHz (a Bluetooth headset in call mode);
- capture is DC-corrected, mixed to mono, resampled with a sinc (FFT) resampler, trimmed to 0.2 s of silence on each side (a 10 ms frame is speech when it is well above the take's own noise floor, so a quiet microphone trims like a loud one), levelled to a −1 dBFS peak (gain capped at +30 dB, as on Android) and given 8 ms edge fades, then quantised to 16-bit **once**, with rounding;
- a take is **rejected** if its peak is below −40 dBFS (no voice reached the microphone), or its speech is shorter than 0.8 s (with "no speech found" when the take itself was 1.5 s or longer); it is **kept but flagged** (and auto-advance stops) if the microphone clipped or the speech-to-room ratio is below 30 dB — record those again somewhere quieter.

Tips: wired or built-in microphone, 15–20 cm from the mouth, same distance and room for every session, no fan or music.

## Building

Linux needs the same packages as the main app's CI (`libasound2-dev libxkbcommon-dev libxkbcommon-x11-dev libwayland-dev libx11-dev libxcb1-dev libfontconfig1-dev`). The `desktop-recorder` GitHub Actions workflow builds and tests it on Ubuntu, Windows and macOS and uploads the three release binaries.

[blaze](https://github.com/indexable-inc/blaze) reads a plain Cargo workspace and needs no configuration of its own, so nothing blaze-specific is checked in. It was tried here on 2026-11-29 (Linux x86-64) and could not build the recorder yet, so Cargo stays the build tool:

- blaze 0.20261127.x (stable and canary) ships no Linux x86-64 build; the installer refuses this machine.
- blaze 0.20261122.0 (v2) installs, but every `blaze check` stops with "the pinned toolchain … not there; run `blaze-toolchain` from its tree": v2 cannot fetch its own toolchain yet, and cutting it needs blaze's source tree and LLVM fork.
- blaze 0.20261105.1 (v1, daemon) starts checking, then its daemon grows past 13 GiB on this crate's gpui graph and the kernel kills it on a 15 GiB machine.
- blaze has no Windows build at all ("Windows is out of scope for now"), so the Windows binary is built with Cargo in any case.
