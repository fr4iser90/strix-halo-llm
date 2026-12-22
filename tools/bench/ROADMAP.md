# Bench roadmap — nice-to-haves

Current suites: `smoke` · `audio` · `image` · `mix` · `throughput` · `sync-models` ·
`index` / `publish` (dashboard built from `output/bench/{mix,audio,image}/latest`) ·
`probe-host`, plus `examples.py` for verifiable request/response payloads.

The earlier roadmap tracked the comparison suites (`capacity` / `dual` / `sched` /
`matrix` / `quality`, halogen). They were **removed 2026-12-22** in the gufo-first
rebuild — the items under them are closed history (`git log`), not wishlist.

## Open

- [ ] Suite-level ETA for `throughput` / `mix` (after first samples)
- [ ] `examples.py` as a `./bench examples` subcommand (today: manual `python3` call)