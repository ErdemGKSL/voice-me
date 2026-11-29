//! Native system tray integration designed specifically for GPUI.
//!
//! Tray menus use [`gpui::MenuItem`] directly and dispatch ordinary GPUI
//! actions. Native backends only receive immutable, platform-neutral snapshots;
//! they never retain or access [`gpui::App`].
//!
//! Select exactly one UI dependency: `gpui-kit` for GPUI Kit's `gpui-pre`
//! types, or `gpui-fast` for GPUI Kit's GPUI Fast types.

// voice-me vendors gpui-tray 0.1.4 to add a GPUI Fast backend (`gpui-fast`):
// upstream only offers `gpui` (Zed), `gpui-kit` (gpui-pre) and `gpui-ce`.
// The upstream `gpui` and `gpui-ce` backends are dropped here because they
// pull a pinned Zed git dependency; the code below is otherwise unchanged.
#[cfg(all(feature = "gpui-kit", feature = "gpui-fast"))]
compile_error!("features `gpui-kit` and `gpui-fast` are mutually exclusive; select exactly one backend");

#[cfg(not(any(feature = "gpui-kit", feature = "gpui-fast")))]
compile_error!("enable exactly one of the `gpui-kit` or `gpui-fast` features");

#[cfg(all(feature = "gpui-kit", not(feature = "gpui-fast")))]
extern crate gpui_kit_backend as gpui;
#[cfg(all(feature = "gpui-fast", not(feature = "gpui-kit")))]
extern crate gpui_fast_backend as gpui;

#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
mod backend;
#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
mod error;
#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
mod icon;
#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
mod menu;
#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
mod tray;

#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
pub use error::{Error, Result};
#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
pub use icon::Icon;
#[cfg(any(feature = "gpui-kit", feature = "gpui-fast"))]
pub use tray::{Tray, TrayBuilder};
