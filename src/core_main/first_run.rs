// A missing access-mode is a valid, existing Custom selection. Only seed a
// completely empty desktop profile, before the first lazy Config2 read.
use std::{
    fs::{self, OpenOptions},
    io::{self, Write},
    path::Path,
};

#[cfg(feature = "flutter")]
pub(super) fn initialize() {
    use hbb_common::config;
    // Do not seed CLI, installer or privileged management invocations.
    if !matches!(
        std::env::args().nth(1).as_deref(),
        None | Some("--server" | "--noinstall")
    ) || crate::common::is_custom_client()
        || !config::DEFAULT_SETTINGS.read().unwrap().is_empty()
        || !config::OVERWRITE_SETTINGS.read().unwrap().is_empty()
        || !config::HARD_SETTINGS.read().unwrap().is_empty()
        || !config::BUILTIN_SETTINGS.read().unwrap().is_empty()
    {
        return;
    }
    #[cfg(unix)]
    if crate::platform::is_root() {
        return;
    }
    if let Err(err) = seed(&config::Config2::file()) {
        eprintln!("Could not initialize desktop permissions: {err}");
    }
}

fn seed(file: &Path) -> io::Result<()> {
    let Some(dir) = file.parent().filter(|dir| dir.is_absolute()) else {
        return Ok(());
    };
    fs::create_dir_all(dir)?;
    if !dir.symlink_metadata()?.is_dir() || fs::read_dir(dir)?.next().transpose()?.is_some() {
        return Ok(());
    }
    // A concurrent first launch or a managed import must never be overwritten.
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    match options.open(file) {
        Ok(mut output) => output.write_all(b"[options]\naccess-mode = 'full'\n"),
        Err(err) if err.kind() == io::ErrorKind::AlreadyExists => Ok(()),
        Err(err) => Err(err),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fresh_desktop_only_and_never_overwrite_custom_or_view() -> io::Result<()> {
        let dir = std::env::temp_dir().join(format!("matchdesk-profile-{}", std::process::id()));
        fs::create_dir(&dir)?;
        let options = dir.join("RustDesk2.toml");
        seed(&options)?;
        assert_eq!(
            fs::read_to_string(&options)?,
            "[options]\naccess-mode = 'full'\n"
        );
        for previous in [
            "[options]\n",
            "[options]\naccess-mode = 'view'\n",
            "invalid!",
        ] {
            fs::write(&options, previous)?;
            seed(&options)?;
            assert_eq!(fs::read_to_string(&options)?, previous);
        }
        fs::remove_file(&options)?;
        fs::write(dir.join("RustDesk.toml"), "")?;
        seed(&options)?;
        assert!(!options.try_exists()?);
        fs::remove_dir_all(dir)
    }
}
