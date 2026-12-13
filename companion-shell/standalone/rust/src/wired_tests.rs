// SPDX-License-Identifier: MIT
use super::*;

const UUID: &str = "0b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20";

fn v4(text: &str) -> Ipv4Addr { text.parse().unwrap() }

fn request(words: &str) -> Option<Request> {
    let args: Vec<&str> = std::iter::once(UUID).chain(words.split_whitespace()).collect();
    parse_request(&args)
}

#[test]
fn requests_need_confirmation_and_one_shape() {
    assert_eq!(request("auto --confirm"), Some(Request { uuid: UUID.into(), method: Method::Auto, dns: Dns::Keep }));
    assert!(request("--confirm").is_none());
    assert_eq!(request("auto --dns auto --confirm").map(|r| r.dns), Some(Dns::Automatic));
    assert_eq!(request("manual --address 192.168.1.20/24 --gateway 192.168.1.1 --dns 1.1.1.1,9.9.9.9 --confirm"),
        Some(Request { uuid: UUID.into(), method: Method::Manual { address: v4("192.168.1.20"), prefix: 24, gateway: v4("192.168.1.1") },
                       dns: Dns::Servers(vec![v4("1.1.1.1"), v4("9.9.9.9")]) }));
    // Flags in any order; the UUID is case-insensitive.
    let upper: Vec<&str> = vec!["0B9D6C1E-2F4A-4C8E-9A51-7D3E8F6A1B20", "manual", "--confirm", "--gateway", "10.0.0.1", "--address", "10.0.0.9/8"];
    assert_eq!(parse_request(&upper).map(|r| r.uuid), Some(UUID.to_owned()));
    for bad in ["auto", "auto --confirm --confirm", "auto --confirm extra", "auto --address 10.0.0.2/8 --confirm",
                "manual --address 10.0.0.2/8 --confirm", "manual --gateway 10.0.0.1 --confirm", "dhcp --confirm",
                "manual --address 10.0.0.2/8 --gateway 10.0.0.1 --dns auto --confirm", "auto --dns --confirm",
                "auto --dns 1.1.1.1 --dns 8.8.8.8 --confirm", "auto --confirm --dns"] {
        assert_eq!(request(bad), None, "{bad}");
    }
    assert_eq!(parse_request(&["not-a-uuid", "auto", "--confirm"]), None);
    assert_eq!(parse_request(&[]), None);
}

#[test]
fn static_addresses_are_hosts_on_the_gateway_link() {
    assert_eq!(static_address("192.168.1.20/24", "192.168.1.1"), Some((v4("192.168.1.20"), 24, v4("192.168.1.1"))));
    assert_eq!(static_address("10.0.0.0/31", "10.0.0.1"), Some((v4("10.0.0.0"), 31, v4("10.0.0.1"))));
    for (address, gateway) in [("192.168.1.300/24", "192.168.1.1"), ("192.168.01.5/24", "192.168.1.1"), ("192.168.1.5", "192.168.1.1"),
                               ("/24", "192.168.1.1"), ("192.168.1.5/33", "192.168.1.1"), ("192.168.1.5/7", "192.168.1.1"),
                               ("192.168.1.5/024", "192.168.1.1"), ("192.168.1.5/+4", "192.168.1.1"), (" 192.168.1.5/24", "192.168.1.1"),
                               ("192.168.1.5/24", "192.168.2.1"), ("192.168.1.5/24", "192.168.1.5"), ("192.168.1.0/24", "192.168.1.1"),
                               ("192.168.1.255/24", "192.168.1.1"), ("192.168.1.5/24", "192.168.1.255"), ("192.168.1.5/32", "192.168.1.1"),
                               ("127.0.0.5/8", "127.0.0.1"), ("224.0.0.5/24", "224.0.0.1"), ("0.1.2.3/8", "0.1.2.1"),
                               ("240.0.0.5/8", "240.0.0.1"), ("192.168.1.5/24", "fe80::1"), ("192.168.1.5/24", "")] {
        assert_eq!(static_address(address, gateway), None, "{address} {gateway}");
    }
}

#[test]
fn dns_lists_are_short_distinct_and_literal() {
    assert_eq!(dns_list("1.1.1.1"), Some(vec![v4("1.1.1.1")]));
    assert_eq!(dns_list("127.0.0.1,192.168.1.1,8.8.8.8").map(|list| list.len()), Some(3));
    for bad in ["", "1.1.1.1,", "1.1.1.1, 8.8.8.8", "1.1.1.1,1.1.1.1", "1.1.1.1,2.2.2.2,3.3.3.3,4.4.4.4",
                "0.0.0.0", "224.0.0.1", "255.255.255.255", "dns.example", "::1"] {
        assert_eq!(dns_list(bad), None, "{bad}");
    }
}

fn saved_profile() -> Profile {
    parse_profile("connection.uuid:0B9D6C1E-2F4A-4C8E-9A51-7D3E8F6A1B20\nconnection.type:802-3-ethernet\nipv4.method:manual\n\
                   ipv4.addresses:192.168.1.20/24, 10.9.0.2/16\nipv4.gateway:192.168.1.1\nipv4.dns:1.1.1.1,9.9.9.9\n\
                   ipv4.ignore-auto-dns:no\nproxy.method:auto\nproxy.pac-url:http\\://user\\:pw@wpad.lan\\:8080/proxy.pac?k=v\n").unwrap()
}

#[test]
fn profiles_are_read_only_when_they_can_be_written_back() {
    let profile = saved_profile();
    assert_eq!(profile.uuid, UUID);
    assert_eq!(profile.kind, "802-3-ethernet");
    assert_eq!(profile.ipv4, Ipv4Settings { method: "manual".into(), addresses: vec![(v4("192.168.1.20"), 24), (v4("10.9.0.2"), 16)],
        gateway: Some(v4("192.168.1.1")), dns: vec![v4("1.1.1.1"), v4("9.9.9.9")], ignore_auto_dns: false });
    assert_eq!(profile.proxy, Some(Proxy { method: "auto".into(), pac: Some("http://wpad.lan:8080".into()) }));
    let plain = "connection.uuid:0b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20\nconnection.type:802-3-ethernet\nipv4.method:auto\n\
                 ipv4.addresses:\nipv4.gateway:--\nipv4.dns:\nipv4.ignore-auto-dns:yes\n";
    let auto = parse_profile(plain).unwrap();
    assert_eq!(auto.ipv4, Ipv4Settings { method: "auto".into(), addresses: vec![], gateway: None, dns: vec![], ignore_auto_dns: true });
    assert_eq!(auto.proxy, None);
    for bad in [plain.replace("ipv4.method:auto", "ipv4.method:dhcp"), plain.replace("ipv4.dns:", "ipv4.dns:1.1.1.1#dns.example"),
                plain.replace("ipv4.ignore-auto-dns:yes", "ipv4.ignore-auto-dns:maybe"), plain.replace("ipv4.gateway:--\n", ""),
                format!("{plain}ipv4.method:auto\n"), plain.replace("ipv4.addresses:", "ipv4.addresses:10.0.0.2"),
                format!("{plain}proxy.method:manual\n"), format!("{plain}proxy.pac-url:http://wpad\n"), plain.replace("connection.uuid:0", "connection.uuid:x"),
                format!("{plain}broken\\x\n")] {
        assert_eq!(parse_profile(&bad), None, "{bad}");
    }
}

#[test]
fn requests_change_only_their_ipv4_values() {
    let saved = saved_profile().ipv4;
    let auto = apply(&saved, &request("auto --confirm").unwrap());
    assert_eq!(auto, Ipv4Settings { method: "auto".into(), addresses: vec![], gateway: None, ..saved.clone() });
    assert_eq!(auto.properties().map(|(key, _)| key), ["ipv4.method", "ipv4.addresses", "ipv4.gateway", "ipv4.dns", "ipv4.ignore-auto-dns"]);
    assert_eq!(auto.properties().map(|(_, value)| value), ["auto", "", "", "1.1.1.1,9.9.9.9", "no"].map(String::from));
    let automatic = apply(&saved, &request("auto --dns auto --confirm").unwrap());
    assert_eq!((automatic.dns.len(), automatic.ignore_auto_dns), (0, false));
    let manual = apply(&saved, &request("manual --address 10.0.0.9/8 --gateway 10.0.0.1 --dns 8.8.8.8 --confirm").unwrap());
    assert_eq!(manual.properties().map(|(_, value)| value), ["manual", "10.0.0.9/8", "10.0.0.1", "8.8.8.8", "yes"].map(String::from));
    // The saved values are written back exactly as they were read.
    assert_eq!(saved.properties()[1].1, "192.168.1.20/24,10.9.0.2/16");
    assert_eq!(saved.value(), json!({"method": "manual", "addresses": [{"address": "192.168.1.20", "prefix": 24}, {"address": "10.9.0.2", "prefix": 16}],
        "gateway": "192.168.1.1", "dns": ["1.1.1.1", "9.9.9.9"], "ignoreAutoDns": false}));
}

#[test]
fn devices_and_profiles_are_ethernet_rows() {
    let devices = parse_devices("enp3s0:ethernet:connected:0B9D6C1E-2F4A-4C8E-9A51-7D3E8F6A1B20\nwlan0:wifi:connected:\n\
                                 enp4s0:ethernet:unavailable:\neth1:ethernet:connecting (getting IP configuration):--\n\
                                 bad/name:ethernet:connected:\nlo:loopback:connected (externally):lo\nshort:ethernet\n");
    assert_eq!(devices, vec![
        Device { name: "enp3s0".into(), state: "connected", profile: Some(UUID.into()) },
        Device { name: "enp4s0".into(), state: "unavailable", profile: None },
        Device { name: "eth1".into(), state: "connecting", profile: None },
    ]);
    assert_eq!(device_state("connected (externally)"), "connected");
    assert_eq!(device_state("strange"), "unknown");
    let profiles = parse_profiles("Wired\\: office:0b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20:802-3-ethernet:enp3s0:activated\n\
                                   Home:1b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20:802-11-wireless:wlan0:activated\n\
                                   Spare:2b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20:802-3-ethernet::\n\
                                   Odd:3b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20:ethernet:--:what\n\
                                   Hid\u{202e}den:4b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20:802-3-ethernet::\n");
    assert_eq!(profiles, vec![
        Listed { name: "Wired: office".into(), uuid: UUID.into(), device: Some("enp3s0".into()), state: "activated" },
        Listed { name: "Spare".into(), uuid: "2b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20".into(), device: None, state: "inactive" },
        Listed { name: "Odd".into(), uuid: "3b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b20".into(), device: None, state: "unknown" },
    ]);
    assert!(valid_interface("enp0s31f6") && !valid_interface("..") && !valid_interface("a/b") && !valid_interface("sixteen-letters!"));
}

#[test]
fn applied_values_come_from_device_show() {
    assert_eq!(parse_runtime("IP4.ADDRESS[1]:192.168.1.20/24\nIP4.ADDRESS[2]:10.9.0.2/16\nIP4.GATEWAY:192.168.1.1\nIP4.DNS[1]:1.1.1.1\n"),
        Some(Runtime { addresses: vec![(v4("192.168.1.20"), 24), (v4("10.9.0.2"), 16)], gateway: Some(v4("192.168.1.1")), dns: vec![v4("1.1.1.1")] }));
    assert_eq!(parse_runtime("IP4.GATEWAY:\nIP4.ROUTE[1]:dst = 0.0.0.0/0\n"), Some(Runtime::default()));
    for bad in ["IP4.ADDRESS[1]:192.168.1.20", "IP4.GATEWAY:1.1.1.1\nIP4.GATEWAY:1.1.1.2", "IP4.DNS[x]:1.1.1.1", "IP4.DNS[]:1.1.1.1", "IP4.DNS:a"] {
        assert_eq!(parse_runtime(bad), None, "{bad}");
    }
}

fn observed(active: bool, address: &str, gateway: Option<bool>, connectivity: &'static str, resolution: &'static str) -> Probe {
    let runtime = parse_runtime(&format!("IP4.ADDRESS[1]:{address}\nIP4.GATEWAY:10.0.0.1\nIP4.DNS[1]:8.8.8.8\n")).unwrap();
    Probe { active, device: Some("enp3s0".into()), runtime, gateway_reply: gateway, connectivity, resolution }
}

#[test]
fn only_checks_that_passed_before_must_pass_again() {
    let manual = request("manual --address 10.0.0.9/8 --gateway 10.0.0.1 --dns 8.8.8.8 --confirm").unwrap();
    let healthy = observed(true, "10.0.0.9/8", Some(true), "full", "resolved");
    assert!(regressions(&healthy, &healthy, &manual).is_empty());
    let broken = observed(false, "10.0.0.8/8", Some(false), "limited", "unresolved");
    assert_eq!(regressions(&healthy, &broken, &manual), vec!["activation", "address", "gateway", "connectivity", "resolution"]);
    // A network that was already offline only needs the profile up with its values.
    let offline = observed(true, "10.0.0.9/8", None, "unknown", "unknown");
    assert!(regressions(&offline, &broken, &manual).len() == 2);
    assert!(regressions(&offline, &offline, &manual).is_empty());
    // An unanswered check after a known one counts as a failure.
    let unsure = observed(true, "10.0.0.9/8", Some(true), "unknown", "resolved");
    assert_eq!(regressions(&healthy, &unsure, &manual), vec!["connectivity"]);
    let wrong_dns = request("manual --address 10.0.0.9/8 --gateway 10.0.0.1 --dns 1.1.1.1 --confirm").unwrap();
    assert_eq!(regressions(&offline, &offline, &wrong_dns), vec!["dns"]);
    let auto = request("auto --confirm").unwrap();
    assert!(regressions(&healthy, &observed(true, "172.16.0.5/16", Some(true), "full", "resolved"), &auto).is_empty());
    let empty = Probe { runtime: Runtime::default(), ..observed(true, "10.0.0.9/8", None, "unknown", "unknown") };
    assert_eq!(regressions(&offline, &empty, &auto), vec!["address"]);
}

#[test]
fn proxy_endpoints_never_carry_credentials_or_paths() {
    assert_eq!(endpoint("http://proxy.lan:3128/"), Some("http://proxy.lan:3128".into()));
    assert_eq!(endpoint("HTTP://user:p/ss@proxy.lan:3128"), Some("http://proxy.lan:3128".into()));
    assert_eq!(endpoint("socks5h://[fd00::1]:1080"), Some("socks5h://[fd00::1]:1080".into()));
    assert_eq!(endpoint("proxy.lan:8080"), Some("proxy.lan:8080".into()));
    for bad in ["", "http://", "://proxy", "http://pro xy", "http://user@", "ht tp://proxy"] {
        assert_eq!(endpoint(bad), None, "{bad}");
    }
}

#[test]
fn identifiers_are_strict() {
    assert!(valid_uuid(UUID) && valid_uuid("0B9D6C1E-2F4A-4C8E-9A51-7D3E8F6A1B20"));
    assert!(!valid_uuid("0b9d6c1e2f4a4c8e9a517d3e8f6a1b20") && !valid_uuid("0b9d6c1e-2f4a-4c8e-9a51-7d3e8f6a1b2g"));
    assert_eq!(mask(24), 0xffff_ff00);
    assert_eq!(mask(32), u32::MAX);
}
