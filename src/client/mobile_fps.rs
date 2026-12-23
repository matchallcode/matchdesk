use std::collections::HashMap;

pub(super) const KEY: &str = "matchdesk-mobile-fps";

// Old peer profiles contain a synthetic 30 even when the user never chose
// an FPS. Keep explicit custom settings and track new picks independently.
pub(super) fn target(options: &HashMap<String, String>, custom: bool, unrestricted: bool) -> i32 {
    let read = |key: &str| {
        options
            .get(key)
            .and_then(|v| v.parse::<i32>().ok())
            .filter(|v| (5..=120).contains(v))
    };
    let fps = read(KEY)
        .or_else(|| read("custom-fps").filter(|v| custom || *v != 30))
        .unwrap_or(60);
    if unrestricted {
        fps
    } else {
        fps.min(30)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn presets_respect_manual_picks_and_relay_policy() {
        let mut options = HashMap::from([("custom-fps".to_string(), "30".to_string())]);
        assert_eq!(target(&options, false, true), 60);
        assert_eq!(target(&options, true, true), 30);
        for fps in [5, 30, 45, 60, 90, 120] {
            options.insert(KEY.into(), fps.to_string());
            for custom in [false, true] {
                assert_eq!(target(&options, custom, true), fps);
                assert_eq!(target(&options, custom, false), fps.min(30));
            }
        }
        options.insert(KEY.into(), "200".into());
        assert_eq!(target(&options, false, true), 60);
    }
}
