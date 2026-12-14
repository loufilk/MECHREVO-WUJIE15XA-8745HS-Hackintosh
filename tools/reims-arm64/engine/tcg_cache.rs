// SPDX-License-Identifier: GPL-2.0-or-later OR LGPL-3.0-or-later
//! Select the Windows ARM64 TCG translation buffer in the existing -accel option.
//! QEMU accepts several -accel arguments as alternatives, so appending one does
//! not override an already usable accelerator.
use anyhow::{Result, bail};

pub(super) fn arg(
    default: &str,
    windows: bool,
    extra: &[String],
    request: Option<&str>,
) -> Result<String> {
    if !windows || default != "tcg,thread=multi" {
        return Ok(default.to_owned());
    }
    let Some(request) = request else {
        return Ok(default.to_owned());
    };
    if !matches!(request, "1024" | "1536" | "2048") {
        bail!("REIMS_CTL_TCG_CACHE_MIB requires 1024, 1536 or 2048");
    }
    if extra.iter().any(|x| {
        matches!(x.as_str(), "-accel" | "--accel")
            || x.starts_with("-accel=")
            || x.starts_with("--accel=")
            || x.contains("tb-size=")
    }) {
        bail!("choose one TCG cache option, not an extra accelerator");
    }
    Ok(format!("{default},tb-size={request}"))
}

#[cfg(test)]
mod tests {
    use super::arg;

    #[test]
    fn tcg_cache_default_and_native_accels_unchanged() {
        for (base, win, request) in [
            ("tcg,thread=multi", true, None),
            ("tcg,thread=multi", false, Some("1536")),
            ("kvm", false, Some("1536")),
            ("hvf", false, Some("1536")),
            ("whpx", true, Some("1536")),
        ] {
            assert_eq!(arg(base, win, &[], request).unwrap(), base);
        }
    }

    #[test]
    fn tcg_cache_stays_in_single_accelerator() {
        let base = "tcg,thread=multi";
        assert_eq!(
            arg(base, true, &[], Some("1536")).unwrap(),
            "tcg,thread=multi,tb-size=1536"
        );
        for invalid in ["", "0", "10240", "1536,thread=single", "-1"] {
            assert!(arg(base, true, &[], Some(invalid)).is_err());
        }
        for conflict in ["-accel", "--accel", "--accel=tcg", "tcg,tb-size=1024"] {
            assert!(arg(base, true, &[conflict.into()], Some("1536")).is_err());
        }
    }
}
