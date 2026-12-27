# Privacy & Security Model

- **Local only**: server binds `127.0.0.1:5004`; no cloud, no external AI API for core search.
  The only network use is one-time dependency/model download during setup, with user awareness.
- **Explicit folders**: nothing is scanned until the user adds a folder. No whole-disk scan.
- **Read-only indexing**: originals are never modified, moved, renamed, or deleted.
  Deleting the index or removing a folder touches index rows only (tested).
- **Sensitive exclusions by default**: `.env*`, `.ssh`, `.gnupg`, `.aws`, credentials,
  password-manager data, browser profiles (Login Data/Cookies), `AppData`, Windows/system
  and program folders, `.git`, `node_modules`, venvs, key/cert files. Adding a sensitive
  folder is refused unless explicitly overridden; excluded dirs are pruned during scans
  and symlinked directories are never followed.
- **Safe file actions**: open-file/open-folder only accept indexed file IDs, validate the
  real path is inside an authorized folder, and use the OS opener without a shell —
  no arbitrary command execution from user input.
- **Archive safety**: ZIP members are read in memory only, traversal names (`../`) are
  skipped with a warning chunk, and total uncompressed size is capped (zip-bomb guard).
- **No content logging**: errors record filenames and messages, never extracted document text.
  Search history is local, optional, capped at 50, and clearable.
- **Index location**: `./data/index.db` (+ `data/model-cache/`) by default, shown in the UI;
  excluded from Git and from the release ZIP. Never commit personal indexes or model caches.
- Encrypted PDFs are reported, never bypassed. Duplicates are inspect-only, never auto-deleted.
