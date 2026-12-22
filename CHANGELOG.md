# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Versions before 1.0.0 may change
behaviour between minor releases.

## [Unreleased]

### Added

- `dedupe` command: deletes byte-identical copies of a video (same size and SHA-256), keeping the copy
  a Deluge torrent owns.
- `naming.extra_editions` config option: which of Criterion Collection, Remastered, Anniversary Edition
  and 3D are written as a Plex edition.

### Changed

- Version labels carry the source (`- 1080p Remux`, `- 2160p WEB-DL HDR`). A `#N` counter is added only
  when resolution, source and HDR type are all the same.
- Versions are labelled per edition, so an edition with a single file has no version label.
- `#N` counters count within the versions that share a label, and a counter is removed once the label
  is unique.
- A numbered file whose target differs only in the number keeps its name, and a rename onto it is
  skipped as `duplicate target`.

### Fixed

- Versions of one edition that Plex lists as separate entries (one file tagged `{edition-X}`, one not)
  are labelled together; both used to get the same name and one was skipped as `duplicate target`.
- The HDR type (`DV`, `HDR`) is read from the file's name when Plex's library listing does not carry
  it, which it never did, so the label was missing from every name.
- Editions in release-style names (`Directors.Cut`, `Extended`, `Unrated`, `Theatrical`, `IMAX`, ...) are
  kept as `{edition-X}` for movies and as a suffix for episodes. Plex reports an edition only for files
  already tagged, so these were dropped. Files renamed by an earlier version are repaired by the next
  `plan` / `apply`, which reads their original names from `journal.jsonl`.

## [0.2.0] - 2026-10-14

### Added

- `accept_title_changes` config option to let a reviewed title change through.

### Changed

- `compose.example.yml` puts the organizer services in a profile so `docker compose up` does not start them.

## [0.1.0] - 2026-10-13

First public release. Written for one specific setup (see the README).

### Added

- Plex-driven renaming to Plex naming conventions, with torrent-owned files changed through Deluge
  RPC (`plan`, `apply`, `undo`, `watch`).
- `audit` for suspicious Plex matches.
- `clean` for leftovers and Blu-ray/DVD folders, with torrent-owned leftovers deselected in Deluge
  first.
- `move` for relocating files and folders, through Deluge when a torrent owns them.
- `unpack` for leftover rar sets (`unrar` when installed, otherwise 7z), including the hidden
  VobSub files in scene "Subs" archives.
- `ingest` for videos Plex does not track: odd episode numbering, extras folders, OVAs and specials,
  zero-byte stubs, and subtitles left behind by an earlier rename.
- Subtitles in a `Subs` folder follow their video.
- Plex and Deluge reached by container name, falling back to `host.docker.internal`, the Docker
  gateway and localhost.
- Release workflow: tests, sdist and wheel, GHCR image, GitHub release from this changelog.
