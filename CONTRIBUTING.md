# Contributing

Thanks for looking. This is a small fan project; issues and pull requests are welcome.

- **Never include game content** (maps, textures, static meshes, sounds, music, extracted packages) or rendered
  floor plans of stock maps. The repository ships code and documentation only.
- **Never include other people's names** or your own private paths. Enable the privacy hook once per clone:
  `git config core.hooksPath .githooks`, and add your private terms to `config.json` (`"privateTerms": [...]`).
- Keep UT3 code here; UT99, UT2003, UT2004 and UT4 code belong in their own toolkits: the engines and file formats
  differ.
- Describe how you tested: which maps (and game types), which UT3 version (patch, Titan Pack, Black Edition).
- `CLAUDE.md` lists the binary-format traps that are already solved. Please read it before debugging the readers.
