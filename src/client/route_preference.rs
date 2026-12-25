//! Prefer reachable paths already negotiated for this connection. No discovery,
//! address cache, new ports or implicit enabling of a disabled transport.
use hbb_common::{
    futures::future::{select_ok, BoxFuture},
    tokio::time::{timeout, Duration},
    ResultType,
};
use serde::Deserialize;
use std::net::IpAddr;

pub(super) fn retry_handshake_via_relay(direct: bool, typ: &str, relay_server: &str) -> bool {
    (direct || typ == "WebRTC") && !relay_server.is_empty()
}

// The UDP/TCP and IPv6 races need no DTLS setup. Give a still-pending direct
// handshake a short head start over a ready relay, even if the configured
// WebRTC preference window is much longer.
const CLASSIC_GRACE_MS: u64 = 350;

/// Called with the two classic legs *after* the existing peer handshake. Only
/// supersede an authenticated relay for the same authenticated peer. Preserve
/// first-success behavior for legacy unsigned sessions.
pub(super) async fn prefer_direct<'a, T: 'a>(
    attempts: Vec<BoxFuture<'a, ResultType<T>>>,
    window_ms: u64,
    route: impl Fn(&T) -> (bool, Option<&[u8]>),
) -> ResultType<T> {
    let (first, remaining) = select_ok(attempts).await?;
    if let (false, Some(key)) = route(&first) {
        if !remaining.is_empty() && window_ms > 0 {
            let grace = Duration::from_millis(window_ms.min(CLASSIC_GRACE_MS));
            if let Ok(Ok((other, _))) = timeout(grace, select_ok(remaining)).await {
                if route(&other) == (true, Some(key)) {
                    return Ok(other);
                }
            }
        }
    }
    Ok(first)
}

/// Feed ICE private LAN host candidates first, then overlay host candidates,
/// then other paths. This is only a scheduling hint for already queued ICE:
/// ICE still checks reachability and nominates the pair. Never rewrite an
/// address, SDP priority, or session key. A shared-range IP alone cannot prove
/// Tailscale membership, so never use this heuristic as a trust or UI signal.
pub(super) fn order_ice(batch: &mut [String]) {
    if batch.len() > 1 {
        batch.sort_by_cached_key(|item| ice_class(item).unwrap_or(2));
    }
}

fn ice_class(json: &str) -> Option<u8> {
    #[derive(Deserialize)]
    struct Candidate<'a> {
        candidate: &'a str,
    }
    let candidate = serde_json::from_str::<Candidate>(json).ok()?.candidate;
    let mut fields = candidate.split_ascii_whitespace();
    let address = fields.nth(4)?;
    if fields.nth(1)? != "typ" {
        return None;
    }
    match fields.next()? {
        "relay" => Some(3),
        "host" => match address.parse().ok()? {
            IpAddr::V4(ip) if ip.is_private() => Some(0),
            // 100.64.0.0/10 and the Tailscale ULA prefix fd7a:115c:a1e0::/48.
            IpAddr::V4(ip) if ip.octets()[0] == 100 && ip.octets()[1] & 0xc0 == 64 => Some(1),
            IpAddr::V6(ip) if ip.segments()[..3] == [0xfd7a, 0x115c, 0xa1e0] => Some(1),
            IpAddr::V6(ip) if ip.segments()[0] & 0xfe00 == 0xfc00 => Some(0),
            _ => None,
        },
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use hbb_common::{futures::FutureExt, tokio};

    #[test]
    fn failed_id_handshake_retries_only_with_a_fresh_relay_path() {
        for typ in ["TCP", "UDP", "IPv6", "WebRTC"] {
            assert!(retry_handshake_via_relay(true, typ, "relay"), "{typ}");
            assert!(!retry_handshake_via_relay(true, typ, ""));
        }
        // TURN may still need the existing WebRTC fallback.
        assert!(retry_handshake_via_relay(false, "WebRTC", "relay"));
        for typ in ["Relay", "WebSocket"] {
            assert!(!retry_handshake_via_relay(false, typ, "relay"));
        }
    }

    #[test]
    fn batches_prioritize_lan_and_overlay_without_rewriting_candidates() {
        let item = |ip: &str, typ: &str| {
            format!(r#"{{"candidate":"candidate:1 1 udp 100 {ip} 4000 typ {typ}"}}"#)
        };
        let relay = item("192.168.0.8", "relay");
        let public = item("100.128.0.1", "host");
        let overlay = item("100.100.1.1", "host");
        let overlay_v6 = item("fd7a:115c:a1e0::1", "host");
        let lan = item("192.168.1.2", "host");
        let mut batch = [
            relay.clone(),
            overlay.clone(),
            public.clone(),
            overlay_v6.clone(),
            lan.clone(),
        ];
        order_ice(&mut batch);
        assert_eq!(batch, [lan, overlay, overlay_v6, public, relay]);
    }

    type Route = (bool, Option<&'static [u8]>);

    #[tokio::test]
    async fn only_a_matching_verified_direct_leg_can_supersede_the_relay() {
        let relay: Route = (false, Some(b"same"));
        for (key, wins) in [
            (None, false),
            (Some(b"else".as_slice()), false),
            (Some(b"same".as_slice()), true),
        ] {
            let direct = (true, key);
            let got = prefer_direct(
                vec![
                    async move { Ok(relay) }.boxed(),
                    async move { Ok(direct) }.boxed(),
                ],
                350,
                |r| *r,
            )
            .await
            .unwrap();
            assert_eq!(got, if wins { direct } else { relay });
        }
    }

    #[tokio::test]
    async fn a_stalled_punch_does_not_block_a_ready_relay() {
        let relay: Route = (false, Some(b"same"));
        let got = timeout(
            Duration::from_secs(2),
            prefer_direct(
                vec![
                    async move { Ok(relay) }.boxed(),
                    std::future::pending().boxed(),
                ],
                5,
                |r| *r,
            ),
        )
        .await
        .unwrap()
        .unwrap();
        assert_eq!(got, relay);
    }
}
