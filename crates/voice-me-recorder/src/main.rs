//! `voice-me-recorder` — reads a Turkish sentence at you, saves what you say,
//! and exports a zip the Colab notebook trains a Piper voice from.
//!
//! ```text
//! voice-me-recorder [--dir <folder>] [--sentences <id|text csv>] [--import <zip>]
//! ```
//!
//! Keys: `Space` record / stop, `P` play, `←` `→` previous / next,
//! `Enter` next sentence without a recording, `Delete` remove the take.
//! Every take is written to disk the moment it stops, so closing the
//! window loses nothing; **Yedekle** writes a zip another PC can
//! **İçe aktar** to carry on from the same sentence.

#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

use std::collections::HashMap;
use std::io::Cursor;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use gpui_kit::component::{
    ActiveTheme as _, Disableable as _, IndexPath, Root, Sizable as _, StyledExt as _,
    alert::Alert,
    button::{Button, ButtonVariants as _},
    h_flex,
    input::{Input, InputState},
    label::Label,
    progress::Progress,
    select::{Select, SelectEvent, SelectState},
    switch::Switch,
    v_flex,
};
use gpui_kit::prelude::FluentBuilder as _;
use gpui_kit::{
    AppContext as _, Context, Entity, FocusHandle, Focusable as _, InteractiveElement as _, IntoElement,
    KeyDownEvent, ParentElement as _, PathPromptOptions, Render, SharedString, Styled as _,
    Window, WindowBounds, WindowOptions, div, px, size,
};
use rodio::{Decoder, DeviceSinkBuilder, MixerDeviceSink};
use voice_me_recorder::audio;
use voice_me_recorder::export;
use voice_me_recorder::sentences::{self, Sentence};
use voice_me_recorder::session::{self, Session};

/// A take is cut off here.
const MAX_TAKE: Duration = Duration::from_secs(30);

/// A live microphone capture.
struct ActiveCapture {
    _stream: cpal::Stream,
    samples: Arc<Mutex<Vec<f32>>>,
    rate: u32,
    channels: u16,
    started: Instant,
}

/// Every input device by name, and the default one's name.
fn input_devices() -> (Vec<String>, Option<String>) {
    let host = cpal::default_host();
    let names = host
        .input_devices()
        .map(|devices| devices.map(|d| d.to_string()).collect())
        .unwrap_or_default();
    (names, host.default_input_device().map(|d| d.to_string()))
}

/// The input format with the highest sample rate (up to 48 kHz), preferring
/// float over 16-bit and mono or stereo: the OS default is often a
/// telephone-band 16 kHz when a Bluetooth headset is the default device.
fn best_config(device: &cpal::Device) -> Result<cpal::SupportedStreamConfig, String> {
    let default = device
        .default_input_config()
        .map_err(|e| format!("Mikrofon ayarı okunamadı: {e}"))?;
    let best = device
        .supported_input_configs()
        .into_iter()
        .flatten()
        .filter(|range| range.channels() <= 2)
        .filter(|range| matches!(range.sample_format(), cpal::SampleFormat::F32 | cpal::SampleFormat::I16))
        .map(|range| {
            let rate = 48_000.clamp(range.min_sample_rate(), range.max_sample_rate());
            range.with_sample_rate(rate)
        })
        .max_by_key(|config| {
            (
                config.sample_rate(),
                config.sample_format() == cpal::SampleFormat::F32,
            )
        });
    Ok(match best {
        Some(best) if best.sample_rate() > default.sample_rate() => best,
        _ => default,
    })
}

impl ActiveCapture {
    /// `device`: a name from [`input_devices`]; the system default when
    /// `None` or no longer plugged in.
    fn start(device: Option<&str>) -> Result<Self, String> {
        let host = cpal::default_host();
        let device = device
            .and_then(|name| host.input_devices().ok()?.find(|d| d.to_string() == name))
            .or_else(|| host.default_input_device())
            .ok_or("Mikrofon bulunamadı")?;
        let config = best_config(&device)?;
        let (format, rate, channels) = (config.sample_format(), config.sample_rate(), config.channels());
        let stream_config: cpal::StreamConfig = config.into();
        let samples: Arc<Mutex<Vec<f32>>> = Arc::new(Mutex::new(Vec::new()));
        let err_fn = |_err: cpal::Error| {};
        let push = |samples: &Arc<Mutex<Vec<f32>>>| {
            let samples = samples.clone();
            move |chunk: &mut dyn Iterator<Item = f32>| {
                if let Ok(mut buffer) = samples.lock() {
                    buffer.extend(chunk);
                }
            }
        };
        let stream = match format {
            cpal::SampleFormat::F32 => {
                let push = push(&samples);
                device.build_input_stream(
                    stream_config,
                    move |data: &[f32], _: &cpal::InputCallbackInfo| push(&mut data.iter().copied()),
                    err_fn,
                    None,
                )
            }
            cpal::SampleFormat::I16 => {
                let push = push(&samples);
                device.build_input_stream(
                    stream_config,
                    move |data: &[i16], _: &cpal::InputCallbackInfo| {
                        push(&mut data.iter().map(|s| *s as f32 / i16::MAX as f32))
                    },
                    err_fn,
                    None,
                )
            }
            cpal::SampleFormat::U16 => {
                let push = push(&samples);
                device.build_input_stream(
                    stream_config,
                    move |data: &[u16], _: &cpal::InputCallbackInfo| {
                        push(&mut data.iter().map(|s| (*s as f32 - 32768.0) / 32768.0))
                    },
                    err_fn,
                    None,
                )
            }
            other => return Err(format!("Desteklenmeyen mikrofon biçimi: {other:?}")),
        }
        .map_err(|e| format!("Mikrofon açılamadı: {e}"))?;
        stream.play().map_err(|e| format!("Mikrofon başlatılamadı: {e}"))?;
        Ok(Self { _stream: stream, samples, rate, channels, started: Instant::now() })
    }

    /// The loudest sample of roughly the last 60 ms.
    fn level(&self) -> f32 {
        let window = (self.rate as usize * usize::from(self.channels)) / 16;
        self.samples.lock().map_or(0.0, |buffer| {
            let from = buffer.len().saturating_sub(window);
            buffer[from..].iter().fold(0.0_f32, |peak, s| peak.max(s.abs()))
        })
    }

    fn finish(self) -> (Vec<f32>, u32, u16) {
        let samples = self.samples.lock().map(|b| b.clone()).unwrap_or_default();
        (samples, self.rate, self.channels)
    }
}

#[derive(Clone)]
enum Status {
    Info(SharedString),
    Success(SharedString),
    Warning(SharedString),
    Error(SharedString),
}

/// What a finished take turned into, worked out off the UI thread.
struct Processed {
    id: String,
    quality: audio::Quality,
    seconds: f32,
}

struct RecorderView {
    sentences: Vec<Sentence>,
    session: Session,
    /// Seconds of each recorded sentence.
    seconds: HashMap<String, f32>,
    index: usize,
    capture: Option<ActiveCapture>,
    playback: Option<MixerDeviceSink>,
    auto_advance: bool,
    /// A take is being processed, or a zip written or read.
    busy: bool,
    mic_select: Option<Entity<SelectState<Vec<String>>>>,
    mic: Option<String>,
    sync_speaker: bool,
    status: Status,
    speaker_input: Entity<InputState>,
    focus_handle: FocusHandle,
}

fn format_duration(seconds: f32) -> String {
    let total = seconds.round() as u64;
    format!("{} sa {:02} dk {:02} sn", total / 3600, total % 3600 / 60, total % 60)
}

/// Turn a raw take into the saved clip, or say why it was not kept. Runs on
/// a background thread: resampling 30 s of 48 kHz audio takes long enough
/// to drop frames.
fn process_take(
    session: &Session,
    id: String,
    raw: &[f32],
    rate: u32,
    channels: u16,
) -> Result<Processed, String> {
    let (clip, quality) = audio::prepare(raw, rate, channels)?;
    if let Some(reason) = quality.rejection() {
        return Err(reason);
    }
    session.save(&id, &audio::wav_bytes(&clip)?)?;
    Ok(Processed { id, quality, seconds: clip.len() as f32 / audio::TARGET_RATE as f32 })
}

impl RecorderView {
    fn new(
        sentences: Vec<Sentence>,
        session: Session,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Self {
        let seconds = session.recorded_seconds();
        let speaker = if session.has_speaker() { session.speaker() } else { String::new() };
        let speaker_input = cx.new(|cx| {
            InputState::new(window, cx)
                .placeholder("Konuşmacı adı")
                .default_value(speaker)
        });
        let (devices, default_device) = input_devices();
        let mic = session.mic().filter(|name| devices.contains(name)).or(default_device);
        let mic_select = if devices.is_empty() {
            None
        } else {
            let index = mic.as_ref().and_then(|name| devices.iter().position(|d| d == name)).map(IndexPath::new);
            let state = cx.new(|cx| SelectState::new(devices, index, window, cx));
            cx.subscribe(&state, |this, _state, event, cx| {
                let SelectEvent::Confirm(value) = event;
                this.mic = value.clone();
                this.status = match this.session.set_mic(value.as_deref()) {
                    Ok(()) => Status::Success(format!("Mikrofon: {}", value.as_deref().unwrap_or("sistem varsayılanı")).into()),
                    Err(error) => Status::Error(error.into()),
                };
                cx.notify();
            })
            .detach();
            Some(state)
        };
        let focus_handle = cx.focus_handle();
        window.focus(&focus_handle, cx);
        let mut view = Self {
            sentences,
            session,
            seconds,
            index: 0,
            capture: None,
            playback: None,
            auto_advance: true,
            busy: false,
            mic_select,
            mic,
            sync_speaker: false,
            status: Status::Info("Kaydet'e bas (Space), cümleyi oku, bitince tekrar bas.".into()),
            speaker_input,
            focus_handle,
        };
        view.index = view.next_unrecorded_from(0).unwrap_or(0);
        view
    }

    fn current(&self) -> Option<&Sentence> {
        self.sentences.get(self.index)
    }

    fn is_recorded(&self, id: &str) -> bool {
        self.seconds.contains_key(id)
    }

    fn next_unrecorded_from(&self, from: usize) -> Option<usize> {
        let ids: Vec<&str> = self.sentences.iter().map(|s| s.id.as_str()).collect();
        sentences::next_unrecorded(&ids, from, |id| self.is_recorded(id))
    }

    fn goto(&mut self, index: usize, cx: &mut Context<Self>) {
        if self.capture.is_some() || self.busy || self.sentences.is_empty() {
            return;
        }
        self.index = index.min(self.sentences.len() - 1);
        self.playback = None;
        cx.notify();
    }

    fn next(&mut self, cx: &mut Context<Self>) {
        self.goto(self.index + 1, cx);
    }

    fn previous(&mut self, cx: &mut Context<Self>) {
        self.goto(self.index.saturating_sub(1), cx);
    }

    fn next_open(&mut self, cx: &mut Context<Self>) {
        match self.next_unrecorded_from(self.index + 1) {
            Some(index) => self.goto(index, cx),
            None => {
                self.status = Status::Success("Tüm cümleler kaydedildi. Eğitim zip'ini oluşturabilirsin.".into());
                cx.notify();
            }
        }
    }

    fn toggle_record(&mut self, cx: &mut Context<Self>) {
        if self.busy {
            return;
        }
        if self.capture.is_some() {
            self.stop_record(cx);
        } else {
            self.start_record(cx);
        }
    }

    fn start_record(&mut self, cx: &mut Context<Self>) {
        if self.current().is_none() {
            return;
        }
        self.playback = None;
        match ActiveCapture::start(self.mic.as_deref()) {
            Ok(capture) => {
                self.status = if capture.rate < 44_100 {
                    Status::Warning(format!("Mikrofon yalnızca {} Hz veriyor (Bluetooth kulaklık olabilir); kalite düşer. Kablolu ya da dahili mikrofon seç.", capture.rate).into())
                } else {
                    Status::Info("Kayıt yapılıyor… bitince Durdur'a bas (Space).".into())
                };
                self.capture = Some(capture);
                cx.spawn(async move |this, cx| {
                    loop {
                        cx.background_executor().timer(Duration::from_millis(60)).await;
                        let Ok(still) = this.update(cx, |view, cx| {
                            let over = view
                                .capture
                                .as_ref()
                                .is_some_and(|c| c.started.elapsed() > MAX_TAKE);
                            if over {
                                view.stop_record(cx);
                            }
                            cx.notify();
                            view.capture.is_some()
                        }) else {
                            break;
                        };
                        if !still {
                            break;
                        }
                    }
                })
                .detach();
            }
            Err(error) => self.status = Status::Error(error.into()),
        }
        cx.notify();
    }

    fn stop_record(&mut self, cx: &mut Context<Self>) {
        let Some(capture) = self.capture.take() else { return };
        let (raw, rate, channels) = capture.finish();
        let Some(id) = self.current().map(|s| s.id.clone()) else { return };
        self.busy = true;
        self.status = Status::Info("İşleniyor…".into());
        let session = self.session.clone();
        cx.spawn(async move |this, cx| {
            let result = cx
                .background_executor()
                .spawn(async move { process_take(&session, id, &raw, rate, channels) })
                .await;
            this.update(cx, |view, cx| {
                view.busy = false;
                match result {
                    Ok(Processed { id, quality, seconds }) => {
                        view.seconds.insert(id, seconds);
                        let snr = quality.snr_db.map_or(String::new(), |snr| format!(", SNR {snr:.0} dB"));
                        view.status = if quality.clipped() {
                            Status::Warning("Kaydedildi ama ses patlamış (clipping); mikrofon seviyesini düşürüp yeniden kaydet.".into())
                        } else if quality.noisy() {
                            Status::Warning(format!("Kaydedildi ama ortam gürültülü{snr}; daha sessiz bir yerde yeniden kaydet.").into())
                        } else {
                            Status::Success(format!("Kaydedildi ({seconds:.1} sn{snr}).").into())
                        };
                        if view.auto_advance && !quality.clipped() && !quality.noisy() {
                            if let Some(next) = view.next_unrecorded_from(view.index + 1) {
                                view.index = next;
                            }
                        }
                    }
                    Err(error) => view.status = Status::Error(error.into()),
                }
                cx.notify();
            })
            .ok();
        })
        .detach();
        cx.notify();
    }

    fn play(&mut self, cx: &mut Context<Self>) {
        if self.capture.is_some() {
            return;
        }
        let Some(id) = self.current().map(|s| s.id.clone()) else { return };
        let Some(bytes) = self.session.load(&id) else {
            self.status = Status::Error("Bu cümle için kayıt yok.".into());
            cx.notify();
            return;
        };
        let played = DeviceSinkBuilder::open_default_sink()
            .map_err(|e| format!("Ses çıkışı açılamadı: {e}"))
            .and_then(|sink| {
                let decoder = Decoder::new(Cursor::new(bytes)).map_err(|e| format!("Kayıt çözülemedi: {e}"))?;
                sink.mixer().add(decoder);
                Ok(sink)
            });
        match played {
            Ok(sink) => self.playback = Some(sink),
            Err(error) => self.status = Status::Error(error.into()),
        }
        cx.notify();
    }

    fn delete_take(&mut self, cx: &mut Context<Self>) {
        if self.capture.is_some() || self.busy {
            return;
        }
        if let Some(id) = self.current().map(|s| s.id.clone()) {
            self.playback = None;
            self.session.delete(&id);
            if self.seconds.remove(&id).is_some() {
                self.status = Status::Info("Kayıt silindi.".into());
            }
        }
        cx.notify();
    }

    fn save_speaker(&mut self, cx: &mut Context<Self>) {
        let name = self.speaker_input.read(cx).value().trim().to_string();
        if name.is_empty() {
            return;
        }
        self.status = match self.session.set_speaker(&name) {
            Ok(()) => Status::Success(format!("Konuşmacı: {}", self.session.speaker()).into()),
            Err(error) => Status::Error(error.into()),
        };
        cx.notify();
    }

    fn export_dir(&self) -> PathBuf {
        self.session.dir().join("exports")
    }

    /// Ask where to save the zip (a synced Drive or OneDrive folder works,
    /// like on Android), then write it. `backup`: the resumable zip instead
    /// of the training zip. Where the system has no save dialog the zip
    /// goes to the session's `exports` folder.
    fn export(&mut self, backup: bool, cx: &mut Context<Self>) {
        if self.busy || self.capture.is_some() {
            return;
        }
        self.save_speaker(cx);
        let kind = if backup {
            export::Kind::Backup { next_id: self.current().map(|s| s.id.clone()).unwrap_or_default() }
        } else {
            export::Kind::Training
        };
        let dir = self.export_dir();
        if let Err(error) = std::fs::create_dir_all(&dir) {
            self.status = Status::Error(format!("Dışa aktarma klasörü oluşturulamadı: {error}").into());
            cx.notify();
            return;
        }
        let count = export::exportable(&self.session, &self.sentences);
        let name = export::zip_name(&self.session.speaker(), count, &kind);
        let picked = cx.prompt_for_new_path(&dir, Some(&name));
        cx.spawn(async move |this, cx| {
            let target = match picked.await {
                Ok(Ok(Some(path))) => path,
                // Cancelled: nothing is written.
                Ok(Ok(None)) => return,
                // No save dialog (e.g. no XDG portal on Linux).
                _ => dir.join(name),
            };
            this.update(cx, |view, cx| view.write_export(target, kind, cx)).ok();
        })
        .detach();
    }

    fn write_export(&mut self, path: PathBuf, kind: export::Kind, cx: &mut Context<Self>) {
        self.busy = true;
        self.status = Status::Info("Zip hazırlanıyor…".into());
        let (session, sentences) = (self.session.clone(), self.sentences.clone());
        cx.spawn(async move |this, cx| {
            let result = cx
                .background_executor()
                .spawn(async move { export::export_to(&session, &sentences, &path, kind) })
                .await;
            this.update(cx, |view, cx| {
                view.busy = false;
                view.status = match result {
                    Ok(summary) => {
                        cx.reveal_path(&summary.path);
                        let skipped = if summary.skipped > 0 {
                            format!(" ({} uygunsuz kayıt atlandı)", summary.skipped)
                        } else {
                            String::new()
                        };
                        Status::Success(
                            format!(
                                "{} cümle, {} → {}{skipped}",
                                summary.count,
                                format_duration(summary.seconds as f32),
                                summary.path.display(),
                            )
                            .into(),
                        )
                    }
                    Err(error) => Status::Error(format!("Dışa aktarılamadı: {error}").into()),
                };
                cx.notify();
            })
            .ok();
        })
        .detach();
        cx.notify();
    }

    fn pick_import(&mut self, cx: &mut Context<Self>) {
        if self.busy || self.capture.is_some() {
            return;
        }
        let picked = cx.prompt_for_paths(PathPromptOptions {
            files: true,
            directories: false,
            multiple: false,
            prompt: Some("İçe aktar".into()),
        });
        cx.spawn(async move |this, cx| {
            if let Ok(Ok(Some(mut paths))) = picked.await
                && let Some(path) = paths.pop()
            {
                this.update(cx, |view, cx| view.import(path, cx)).ok();
            }
        })
        .detach();
    }

    fn import(&mut self, path: PathBuf, cx: &mut Context<Self>) {
        self.busy = true;
        self.status = Status::Info("İçe aktarılıyor…".into());
        let session = self.session.clone();
        cx.spawn(async move |this, cx| {
            let result = cx
                .background_executor()
                .spawn(async move { export::import_zip(&session, &path) })
                .await;
            this.update(cx, |view, cx| {
                view.busy = false;
                match result {
                    Ok(imported) => {
                        view.seconds = view.session.recorded_seconds();
                        view.sync_speaker = true;
                        let resume_at = imported
                            .next_id
                            .as_deref()
                            .and_then(|id| view.sentences.iter().position(|s| s.id == id));
                        if let Some(next) = resume_at.or_else(|| view.next_unrecorded_from(0)) {
                            view.index = next;
                        }
                        view.status = Status::Success(
                            format!(
                                "{} kayıt eklendi, {} zaten vardı, {} atlandı.",
                                imported.added, imported.kept, imported.skipped
                            )
                            .into(),
                        );
                    }
                    Err(error) => view.status = Status::Error(format!("İçe aktarılamadı: {error}").into()),
                }
                cx.notify();
            })
            .ok();
        })
        .detach();
        cx.notify();
    }

    fn on_key_down(&mut self, event: &KeyDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        // Typing a speaker name, or choosing a microphone, must not trigger
        // the shortcuts.
        if self.speaker_input.read(cx).focus_handle(cx).is_focused(window) {
            if matches!(event.keystroke.key.as_str(), "enter" | "escape") {
                self.save_speaker(cx);
                window.focus(&self.focus_handle, cx);
            }
            return;
        }
        if !self.focus_handle.is_focused(window) {
            return;
        }
        match event.keystroke.key.as_str() {
            "space" => self.toggle_record(cx),
            "p" => self.play(cx),
            "right" => self.next(cx),
            "left" => self.previous(cx),
            "enter" => self.next_open(cx),
            "delete" => self.delete_take(cx),
            _ => return,
        }
        cx.stop_propagation();
    }
}

impl Render for RecorderView {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        if std::mem::take(&mut self.sync_speaker) && self.session.has_speaker() {
            let speaker = self.session.speaker();
            self.speaker_input
                .update(cx, |state, cx| state.set_value(speaker, window, cx));
        }
        let recording = self.capture.is_some();
        let busy = self.busy;
        let total = self.sentences.len();
        let done = self.seconds.len();
        let recorded_seconds: f32 = self.seconds.values().sum();
        let current = self.current().cloned();
        let has_take = current.as_ref().is_some_and(|s| self.is_recorded(&s.id));
        let theme = cx.theme().clone();

        let status = match self.status.clone() {
            Status::Info(text) => Alert::info("status", text),
            Status::Success(text) => Alert::success("status", text),
            Status::Warning(text) => Alert::warning("status", text),
            Status::Error(text) => Alert::error("status", text),
        };

        // The take in progress: a level meter and how long it has run, so
        // the state is told by text as well as by the red mark.
        let meter = self.capture.as_ref().map(|capture| {
            let elapsed = capture.started.elapsed().as_secs_f32();
            h_flex()
                .gap_3()
                .items_center()
                .child(div().size_2p5().rounded_full().flex_none().bg(theme.danger))
                .child(div().flex_none().child(format!(
                    "Kayıt yapılıyor · {elapsed:.1} / {} sn",
                    MAX_TAKE.as_secs()
                )))
                .child(
                    Progress::new("level")
                        .flex_1()
                        .color(theme.success)
                        .value((capture.level() * 300.0).min(100.0))
                        .accessibility_label("Mikrofon seviyesi"),
                )
        });

        let fields = h_flex()
            .gap_4()
            .items_end()
            .flex_wrap()
            .child(
                v_flex()
                    .gap_1()
                    .child(Label::new("Konuşmacı").text_sm().text_color(theme.muted_foreground))
                    .child(
                        h_flex()
                            .gap_2()
                            .child(div().w_56().child(Input::new(&self.speaker_input).disabled(recording || busy)))
                            .child(
                                Button::new("save-speaker")
                                    .outline()
                                    .label("Adı kaydet")
                                    .disabled(recording || busy)
                                    .on_click(cx.listener(|this, _, _, cx| this.save_speaker(cx))),
                            ),
                    ),
            )
            .child(
                v_flex()
                    .gap_1()
                    .flex_1()
                    .min_w_64()
                    .child(Label::new("Mikrofon").text_sm().text_color(theme.muted_foreground))
                    .child(match self.mic_select.clone() {
                        Some(select) => Select::new(&select)
                            .placeholder("Sistem varsayılanı")
                            .disabled(recording || busy)
                            .into_any_element(),
                        None => div()
                            .text_color(theme.danger)
                            .child("Mikrofon bulunamadı. Bir mikrofon bağlayıp uygulamayı yeniden aç.")
                            .into_any_element(),
                    }),
            );

        let sentence_card = v_flex()
            .flex_1()
            .min_h_0()
            .justify_center()
            .gap_3()
            .p_6()
            .rounded_lg()
            .border_1()
            .border_color(if recording { theme.danger } else { theme.border })
            .bg(theme.secondary)
            .child(div().text_sm().text_color(theme.muted_foreground).child(format!(
                "Cümle {} / {}  ·  {}",
                (self.index + 1).min(total),
                total,
                if has_take {
                    format!("kaydedildi ({:.1} sn)", current.as_ref().and_then(|s| self.seconds.get(&s.id)).copied().unwrap_or(0.0))
                } else {
                    "henüz kayıt yok".to_string()
                }
            )))
            .child(div().text_3xl().line_height(gpui_kit::relative(1.35)).child(
                current.map_or_else(|| "Cümle listesi boş.".to_string(), |s| s.text),
            ));

        let take_actions = h_flex()
            .gap_2()
            .items_center()
            .flex_wrap()
            .child(
                Button::new("record")
                    .primary()
                    .large()
                    .min_w_48()
                    .label(if recording { "Durdur (Space)" } else { "Kaydet (Space)" })
                    .loading(busy && !recording)
                    .disabled(busy || total == 0)
                    .on_click(cx.listener(|this, _, _, cx| this.toggle_record(cx))),
            )
            .child(
                Button::new("play")
                    .outline()
                    .label("Dinle (P)")
                    .disabled(recording || busy || !has_take)
                    .on_click(cx.listener(|this, _, _, cx| this.play(cx))),
            )
            .child(
                Button::new("delete")
                    .ghost()
                    .label("Kaydı sil (Del)")
                    .disabled(recording || busy || !has_take)
                    .on_click(cx.listener(|this, _, _, cx| this.delete_take(cx))),
            )
            .child(div().flex_1())
            .child(
                Button::new("prev")
                    .ghost()
                    .label("← Önceki")
                    .disabled(recording || busy)
                    .on_click(cx.listener(|this, _, _, cx| this.previous(cx))),
            )
            .child(
                Button::new("next")
                    .ghost()
                    .label("Sonraki →")
                    .disabled(recording || busy)
                    .on_click(cx.listener(|this, _, _, cx| this.next(cx))),
            )
            .child(
                Button::new("next-open")
                    .outline()
                    .label("Sıradaki boş cümle (Enter)")
                    .disabled(recording || busy)
                    .on_click(cx.listener(|this, _, _, cx| this.next_open(cx))),
            );

        let dataset_actions = h_flex()
            .gap_2()
            .items_center()
            .flex_wrap()
            .child(
                Switch::new("auto-advance")
                    .checked(self.auto_advance)
                    .label("Kayıttan sonra sıradaki boş cümleye geç")
                    .on_click(cx.listener(|this, checked: &bool, _, cx| {
                        this.auto_advance = *checked;
                        cx.notify();
                    })),
            )
            .child(div().flex_1())
            .child(
                Button::new("export")
                    .outline()
                    .label("Eğitim zip'i…")
                    .tooltip("Colab defterinin eğittiği zip: metadata.csv, wavs/, manifest.json")
                    .disabled(busy || recording || done == 0)
                    .on_click(cx.listener(|this, _, _, cx| this.export(false, cx))),
            )
            .child(
                Button::new("backup")
                    .outline()
                    .label("Yedekle (devam için)…")
                    .tooltip("Aynı dosyalar ve kaldığın cümle; başka bir bilgisayarda ya da telefonda İçe aktar ile devam et")
                    .disabled(busy || recording || done == 0)
                    .on_click(cx.listener(|this, _, _, cx| this.export(true, cx))),
            )
            .child(
                Button::new("import")
                    .outline()
                    .label("İçe aktar…")
                    .tooltip("Bir eğitim ya da yedek zip'i; buradaki kayıtların üzerine yazılmaz")
                    .disabled(busy || recording)
                    .on_click(cx.listener(|this, _, _, cx| this.pick_import(cx))),
            );

        let folder = self.session.dir().to_path_buf();
        v_flex()
            .id("recorder")
            .key_context("Recorder")
            .track_focus(&self.focus_handle)
            .on_key_down(cx.listener(Self::on_key_down))
            .size_full()
            .p_6()
            .gap_4()
            .bg(theme.background)
            .text_color(theme.foreground)
            .child(
                h_flex()
                    .gap_3()
                    .items_baseline()
                    .child(div().text_xl().font_semibold().child("Ses kaydedici"))
                    .child(div().text_color(theme.muted_foreground).child(format!(
                        "{done} / {total} cümle kaydedildi · {}",
                        format_duration(recorded_seconds)
                    ))),
            )
            .child(
                Progress::new("progress")
                    .value(if total == 0 { 0.0 } else { done as f32 * 100.0 / total as f32 })
                    .accessibility_label("Kaydedilen cümleler"),
            )
            .child(fields)
            .child(sentence_card)
            .when_some(meter, |el, meter| el.child(meter))
            .child(status)
            .child(take_actions)
            .child(dataset_actions)
            .child(
                h_flex()
                    .gap_2()
                    .items_center()
                    .text_sm()
                    .text_color(theme.muted_foreground)
                    .child(div().min_w_0().truncate().child(format!("Kayıt klasörü: {}", folder.display())))
                    .child(
                        Button::new("open-folder")
                            .ghost()
                            .small()
                            .label("Klasörü göster")
                            .on_click(cx.listener(move |_, _, _, cx| cx.reveal_path(&folder))),
                    ),
            )
    }
}

fn main() {
    let mut dir = session::default_dir();
    let mut sentences_path: Option<PathBuf> = None;
    let mut import_path: Option<PathBuf> = None;
    let mut args = std::env::args_os().skip(1);
    while let Some(arg) = args.next() {
        match arg.to_str() {
            Some("--dir") => dir = args.next().map(PathBuf::from).unwrap_or(dir),
            Some("--sentences") => sentences_path = args.next().map(PathBuf::from),
            Some("--import") => import_path = args.next().map(PathBuf::from),
            _ => {}
        }
    }

    let sentences = match sentences_path {
        Some(path) => {
            let csv = std::fs::read_to_string(&path).unwrap_or_else(|e| {
                eprintln!("could not read {}: {e}", path.display());
                std::process::exit(2);
            });
            sentences::order_for_coverage(sentences::parse(&csv))
        }
        None => sentences::bundled(),
    };
    let session = Session::open(&dir).unwrap_or_else(|e| {
        eprintln!("{e}");
        std::process::exit(2);
    });
    if let Some(path) = import_path {
        match export::import_zip(&session, &path) {
            Ok(imported) => eprintln!("imported: {imported:?}"),
            Err(error) => eprintln!("import failed: {error}"),
        }
    }

    gpui_kit::application()
        .with_assets(gpui_kit::assets::Assets)
        .run(move |cx| {
            gpui_kit::init(cx);
            let options = WindowOptions {
                app_id: Some("voice-me-recorder".into()),
                window_bounds: Some(WindowBounds::centered(None, size(px(1040.), px(720.)), cx)),
                // Below this the sentence and the action rows stop fitting.
                window_min_size: Some(size(px(720.), px(560.))),
                ..Default::default()
            };
            cx.open_window(options, move |window, cx| {
                let view = cx.new(|cx| RecorderView::new(sentences, session, window, cx));
                cx.new(|cx| Root::new(view, window, cx))
            })
            .expect("failed to open the recorder window");
            cx.activate(true);
        });
}
