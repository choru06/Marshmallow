// SPDX-License-Identifier: MIT
use super::*;

#[test]
fn connectivity_names_follow_network_manager() {
    assert_eq!([0, 1, 2, 3, 4, 5, u32::MAX].map(name), ["unknown", "none", "portal", "limited", "full", "unknown", "unknown"]);
}

#[test]
fn the_device_result_wins_over_the_host_result() {
    assert_eq!(device_result(Some(2), Some(1)), 2, "IPv4 portal, IPv6 none");
    assert_eq!(device_result(Some(2), Some(4)), 4, "reachable over IPv6");
    assert_eq!(device_result(None, Some(7)), 0);
    assert_eq!(device_result(None, None), 0);
    assert_eq!(reply(Some("Cafe"), 2, Some(4)),
               json!({"wifi": "Cafe", "connectivity": "portal", "scope": "device", "loginRequired": true}));
    assert_eq!(reply(Some("Cafe"), 0, Some(2)),
               json!({"wifi": "Cafe", "connectivity": "portal", "scope": "host", "loginRequired": true}));
    assert_eq!(reply(Some("Cafe"), 0, Some(9)),
               json!({"wifi": "Cafe", "connectivity": "unknown", "scope": null, "loginRequired": false}));
    assert_eq!(reply(Some("Home"), 4, Some(2)),
               json!({"wifi": "Home", "connectivity": "full", "scope": "device", "loginRequired": false}));
    assert_eq!(reply(None, 0, Some(2)),
               json!({"wifi": null, "connectivity": "unknown", "scope": null, "loginRequired": false}),
               "no connected Wi-Fi: a host-wide portal is not this network's");
}
