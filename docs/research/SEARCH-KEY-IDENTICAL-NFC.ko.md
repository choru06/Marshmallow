# Shared Unicode search key: skip identical final NFC

Base cd6e95371edb592c25500a3e45a91b89a428ec21. NotesStore and ReaderStore share search_key. Existing ASCII path unchanged. For exact str inputs, normalize NFC, casefold, then if folded equals the already-NFC input, the second NFC is an identity operation and can be omitted. If it differs, retain the exact final normalization, including casefold expansions and combining order. String subclasses use the old normalization sequence. No new cache, index, storage or schema change; no change to original content, search results or order.

## Verification
Actual extracted search_key FNV-1a b03a8100 → 1a6d1dc7, matches_terms 331f603a. CPython 3.13.5: all 1,114,112 code points (including surrogate Python strings), 20,000 seeded mixed Unicode sequences and one subclass comparison equal. 1,134,113 total. A real temporary SQLite 3.46.1 DB fixture used the shipped schema/indexes, unchanged PrivateStorageIdentity/private_path, transaction, _read_rows, _article_filter, article_page and matches_terms bodies; initialization reconstructed outside timing. 1,000 articles across two feeds, 100 matching, requested offset clamped to zero, exact page results on every sample. 101 alternating warm pairs, 4 warmups, perf_counter_ns. Final candidate:
| 1,000 article body query | baseline p50/p95/p99 (ms) | candidate |
|---|---|---|
| Korean, 7,750 chars per body | 69.2108/75.4390/92.3141 | 58.2617/63.9404/72.2659 |
| Mixed, 5,760 chars per body | 92.4538/106.7085/119.4116 | 93.5324/100.9773/105.4925 |

Korean p50 15.8% reduction (1.19x), mixed p50 ~1.2% slower; initial unguarded candidate had noisy higher mixed p99 and was not selected. No general mixed-text acceleration claim. No cold cache/GUI/user-ready time claim. Reproducible full ReaderStore benchmark and exact Unicode regression added. Full repository CI pending.
