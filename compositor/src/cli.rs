// SPDX-License-Identifier: GPL-3.0-or-later
//! Command-line options.

use std::{ffi::OsString, path::PathBuf, time::Duration};

pub const USAGE: &str = "\
usage: marshmallow-compositor [options]

  --backend winit|headless   winit: nested window in the current session (default)
                             headless: no window, CPU (pixman) rendering
  --config PATH              config file (default: $XDG_CONFIG_HOME/marshmallow/compositor.toml)
  --socket NAME              Wayland socket name (default: first free wayland-N)
  --size WxH                 output size in logical pixels (default 1280x800)
  --refresh-mhz RATE         headless refresh in millihertz (default 60000; 1000..1000000)
  --spawn COMMAND            run COMMAND with `sh -c` after start (repeatable)
  --no-autostart             ignore the config's autostart list
  --exit-after SECONDS       quit after SECONDS
  --screenshot PATH          write the composited output to PATH (PNG)
  --screenshot-after SECONDS when to take the screenshot (default 3)
  --probe-drm PATH           read cached DRM topology and print an advisory CRTC plan
  --test-drm PATH CONNECTOR  run atomic TEST_ONLY for one connector on an idle DRM card
  -h, --help                 show this help
  -V, --version              show the version
";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BackendKind {
    Winit,
    Headless,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Options {
    pub backend: BackendKind,
    pub config: Option<PathBuf>,
    pub socket: Option<String>,
    pub size: (i32, i32),
    pub headless_refresh: Option<i32>,
    pub spawn: Vec<String>,
    pub autostart: bool,
    pub exit_after: Option<Duration>,
    pub screenshot: Option<PathBuf>,
    pub screenshot_after: Duration,
}

impl Default for Options {
    fn default() -> Self {
        Self {
            backend: BackendKind::Winit,
            config: None,
            socket: None,
            size: (1280, 800),
            headless_refresh: None,
            spawn: Vec::new(),
            autostart: true,
            exit_after: None,
            screenshot: None,
            screenshot_after: Duration::from_secs(3),
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Command {
    Run(Options),
    ProbeDrm(PathBuf),
    TestDrm(PathBuf, String),
    Help,
    Version,
}

fn seconds(value: &str) -> Result<Duration, String> {
    value
        .parse::<f64>()
        .ok()
        .filter(|secs| secs.is_finite() && *secs >= 0.0 && *secs < 86_400.0 * 365.0)
        .map(Duration::from_secs_f64)
        .ok_or_else(|| format!("invalid number of seconds: {value:?}"))
}

fn size(value: &str) -> Result<(i32, i32), String> {
    let parsed = value.split_once(['x', 'X']).and_then(|(w, h)| {
        let w = w.parse::<i32>().ok()?;
        let h = h.parse::<i32>().ok()?;
        ((64..=16384).contains(&w) && (64..=16384).contains(&h)).then_some((w, h))
    });
    parsed.ok_or_else(|| format!("invalid size {value:?}, expected WxH between 64 and 16384"))
}

fn socket_name(value: &str) -> Result<String, String> {
    let valid = !value.is_empty()
        && value.len() <= 64
        && value
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
        && !value.starts_with('.');
    if valid {
        Ok(value.to_owned())
    } else {
        Err(format!("invalid socket name {value:?}"))
    }
}

pub fn parse<I>(args: I) -> Result<Command, String>
where
    I: IntoIterator<Item = OsString>,
{
    let mut options = Options::default();
    let mut args = args.into_iter().peekable();
    if args.peek().is_some_and(|arg| arg == "--test-drm") {
        args.next();
        let device = args.next().filter(|value| !value.is_empty());
        let connector = args.next().and_then(|value| value.into_string().ok());
        return match (device, connector, args.next()) {
            (Some(path), Some(connector), None) if !connector.is_empty() => {
                Ok(Command::TestDrm(PathBuf::from(path), connector))
            }
            _ => Err("expected --test-drm PATH CONNECTOR".into()),
        };
    }
    while let Some(arg) = args.next() {
        let arg = arg
            .into_string()
            .map_err(|arg| format!("argument is not UTF-8: {arg:?}"))?;
        let mut value = |name: &str| -> Result<String, String> {
            args.next()
                .ok_or_else(|| format!("{name} needs a value"))?
                .into_string()
                .map_err(|value| format!("value of {name} is not UTF-8: {value:?}"))
        };
        match arg.as_str() {
            "-h" | "--help" => return Ok(Command::Help),
            "-V" | "--version" => return Ok(Command::Version),
            "--probe-drm" => return Ok(Command::ProbeDrm(PathBuf::from(value(&arg)?))),
            "--backend" => {
                options.backend = match value(&arg)?.as_str() {
                    "winit" => BackendKind::Winit,
                    "headless" => BackendKind::Headless,
                    other => return Err(format!("unknown backend {other:?}")),
                }
            }
            "--config" => options.config = Some(PathBuf::from(value(&arg)?)),
            "--socket" => options.socket = Some(socket_name(&value(&arg)?)?),
            "--size" => options.size = size(&value(&arg)?)?,
            "--refresh-mhz" => {
                let raw = value(&arg)?;
                options.headless_refresh = Some(raw.parse::<i32>().ok()
                    .filter(|rate| (1_000..=1_000_000).contains(rate))
                    .ok_or_else(|| format!("invalid refresh {raw:?}, expected 1000..1000000 mHz"))?);
            }
            "--spawn" => options.spawn.push(value(&arg)?),
            "--no-autostart" => options.autostart = false,
            "--exit-after" => options.exit_after = Some(seconds(&value(&arg)?)?),
            "--screenshot" => options.screenshot = Some(PathBuf::from(value(&arg)?)),
            "--screenshot-after" => options.screenshot_after = seconds(&value(&arg)?)?,
            other => return Err(format!("unknown option {other:?}")),
        }
    }
    if options.headless_refresh.is_some() && options.backend != BackendKind::Headless {
        return Err("--refresh-mhz is only supported by the headless backend".into());
    }
    Ok(Command::Run(options))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(args: &[&str]) -> Result<Options, String> {
        match parse(args.iter().map(OsString::from))? {
            Command::Run(options) => Ok(options),
            other => Err(format!("unexpected {other:?}")),
        }
    }

    #[test]
    fn no_arguments_give_defaults() {
        assert_eq!(run(&[]), Ok(Options::default()));
    }

    #[test]
    fn headless_backend_is_selectable() {
        assert_eq!(
            run(&["--backend", "headless"]).map(|o| o.backend),
            Ok(BackendKind::Headless)
        );
    }

    #[test]
    fn exit_after_accepts_fractions() {
        assert_eq!(
            run(&["--exit-after", "1.5"]).map(|o| o.exit_after),
            Ok(Some(Duration::from_millis(1500)))
        );
    }

    #[test]
    fn negative_seconds_are_rejected() {
        assert!(run(&["--exit-after", "-1"]).is_err());
    }

    #[test]
    fn size_is_parsed() {
        assert_eq!(run(&["--size", "800x600"]).map(|o| o.size), Ok((800, 600)));
    }

    #[test]
    fn headless_refresh_accepts_fractional_hz_as_integer_millihertz() {
        assert_eq!(run(&["--refresh-mhz", "59940", "--backend", "headless"]).map(|o| o.headless_refresh), Ok(Some(59_940)));
        assert_eq!(run(&["--backend", "headless", "--refresh-mhz", "240000"]).map(|o| o.headless_refresh), Ok(Some(240_000)));
        assert!(run(&["--refresh-mhz", "144000"]).is_err());
        assert!(run(&["--backend", "headless", "--refresh-mhz", "0"]).is_err());
        assert!(run(&["--backend", "headless", "--refresh-mhz", "1000001"]).is_err());
    }

    #[test]
    fn tiny_size_is_rejected() {
        assert!(run(&["--size", "10x10"]).is_err());
    }

    #[test]
    fn socket_name_with_slash_is_rejected() {
        assert!(run(&["--socket", "../evil"]).is_err());
    }

    #[test]
    fn spawn_is_repeatable() {
        assert_eq!(
            run(&["--spawn", "a", "--spawn", "b"]).map(|o| o.spawn),
            Ok(vec!["a".to_owned(), "b".to_owned()])
        );
    }

    #[test]
    fn missing_value_is_an_error() {
        assert!(run(&["--screenshot"]).is_err());
    }

    #[test]
    fn unknown_option_is_an_error() {
        assert!(run(&["--frobnicate"]).is_err());
    }

    #[test]
    fn drm_probe_requires_a_path_and_is_a_separate_command() {
        let fixture_card = "fixture/card0";
        assert_eq!(
            parse(["--probe-drm", fixture_card].iter().map(OsString::from)),
            Ok(Command::ProbeDrm(PathBuf::from(fixture_card))),
        );
        assert!(parse(["--probe-drm"].iter().map(OsString::from)).is_err());
    }

    #[test]
    fn test_drm_requires_an_explicit_device_and_connector() {
        let parsed = parse(["--test-drm", "fixture/card0", "Virtual-1"].iter().map(OsString::from));
        assert_eq!(
            parsed,
            Ok(Command::TestDrm(PathBuf::from("fixture/card0"), "Virtual-1".into()))
        );
        assert!(parse(["--test-drm", "fixture/card0"].iter().map(OsString::from)).is_err());
        assert!(parse(["--test-drm"].iter().map(OsString::from)).is_err());
        assert!(parse(["--test-drm", "fixture/card0", ""].iter().map(OsString::from)).is_err());
        assert!(parse(["--test-drm", "fixture/card0", "Virtual-1", "--backend", "winit"].iter().map(OsString::from)).is_err());
        assert!(parse(["--no-autostart", "--test-drm", "fixture/card0", "Virtual-1"].iter().map(OsString::from)).is_err());
    }


    #[test]
    fn help_wins_over_other_options() {
        assert_eq!(
            parse(["--help"].iter().map(OsString::from)),
            Ok(Command::Help)
        );
    }
}
