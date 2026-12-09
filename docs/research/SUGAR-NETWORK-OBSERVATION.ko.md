# Sugar Network Observation

Baseline a71d92b0f9588771014f91f1316386182dcb86b1. Existing diagnostics deliberately distinguish local link, Internet check and resolver results. Keep those semantics and the explicit external request: no additional network call or timer. Use fixed 20px shape seals for confirmed / attention / failure / unknown independently for connectivity and resolution; accompanying existing text remains the authoritative explanation. Unknown and unavailable are not success. Existing 48px controls and privacy-reduced summary remain.

NetworkCopyButton binds pointer/keyboard activation to the exact observation identity and payload; replacement or an A→B→A change during contact retires the old intent. Address/gateway/DNS and redacted summary use the same guard. Existing copy membership validation remains, and the summary verifies the exact expected text again. No new personal data is included.

New JS test bodies 2/2, 27 assertions V8. QML tests exercise actual held input replacement and status shape; actual Qt CI pending. Register both new modules in start.sh.

Final Node v22.16.0: full existing/new test_network_observation.js 4/4 pass, 106.37ms; production/test/loader hashes 9e6c4379… / ae350958… / bd58a850… match byte-for-byte. Self-review reserves exactly 20px seal layout, adds dispatch revision check, uses static QML test fixture. Paired production diagnostic evidence uses five synthetic replies and real click readback (15 trials per mode), PNG/MP4, narrow/high contrast, geometry and warning JSON. Explicitly checks stub worker property before clicking so no actual network is requested. No Qt results yet.
