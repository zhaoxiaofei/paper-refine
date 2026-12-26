# Read-only filesystem boundaries

## Rule 14.

**Protect evidence bytes and directory entries throughout the run.** The pipeline clears write
permissions on protected trees and also protects the root directory entry.

On protected evidence files and directories, the write bit is UNSET for owner, group and others
where supported. The helper skips symlinks and does not change their targets; existing read and
execute bits are preserved. Protected paths are:

* `<root>/non-revised/raw-data/`, `<root>/non-revised/human-review-feedback/` and
  `<root>/non-revised/llm-review-feedback/` — canonical evidence areas of the pristine copy
  (`PRISTINE_DIR`). Setup creates an absent area EMPTY, so an empty area is protected. An
  `<area>.disabled` or `<area>.off` directory is inert and outside this list. A source's pre-rename
  `raw_data/` is renamed by `setup` inside the pristine copy; afterwards only `raw-data/` exists.
* The read-only author guideline `README-AUTHOR-PROVIDED-INSTRUCTION.xml` in the pristine root or
  `raw-data/`, with documented legacy aliases. Setup creates the default only when no guideline
  exists and clears write bits; a changed, added, symlinked or oversized copy is refused.
* Enabled evidence areas staged for a session; symlinks point to the canonical store, and staged
  copies have the same read-only contract.
* A staged `<sandbox>/feedback/original_submission/` copy (the reviewer-visible manuscript).
* `<root>` itself, as a directory entry: its write bit stays SET because children change, but it is
  never deleted, renamed or moved while a root. Its mutable children keep their own rules.

The `DISPOSITION` authority class is target-read-only and does not weaken this rule or permit any
write to a protected path.

**Strict rule.** On the protected evidence paths and their contents, no write, modification,
deletion or move is allowed — not by a command, stage script, test, agent session, hook, helper
library or operator shortcut. For a protected directory entry, `rmdir`, rename or replacement is a
violation even when files would survive; for `<root>`, this protects the entry itself while its
mutable children keep their own rules.

**Forbidden actions** (illustrative, not exhaustive): `rm`, `rm -rf`, `rmdir`, `unlink`,
`find … -delete`, `git clean`, `git rm`; `mv`, rename, `shutil.move`; `echo >`, `echo >>`, `>`,
`tee`, `dd`, `truncate`, `sed -i`, `perl -i`, `cp`/`rsync` onto them, `Path.write_text`/
`write_bytes`, `open(..., "w"|"a"|"x")`, DOCX/XLSX saves targeting them, or a stage writing output
there; `chmod`, `chown`, `chgrp`, `setfacl`, `touch`, `cp -p`, `rsync -a`, `ln -sf` over an entry;
or anything through a symlink, hard link or mount targeting them.

**Allowed actions.** Anything that only READS is permitted and must keep working: `ls`, `find`
(without mutation), `stat`, `file`, `cat`, `head`, `tail`, `wc`, `sort`, `uniq`, `grep`, `awk`,
`sha256sum`, read-only opening, copying FROM them to a writable destination, and creating a symlink
to them in an owned writable directory. The ONE sanctioned rename is `setup`'s one-time migration of
a source's pre-rename `raw_data/` to `raw-data/` while materializing the pristine copy; it leaves
`--source` untouched and no later command may repeat it. The orchestrator may remove its own sandbox
link during rebuild without following it or modifying its target. The pipeline may apply the
read-only bit (`make_tree_readonly`) from setup, pristine/sandbox materializers and journal staging:
that is the ONE accepted chmod, only removes write permission, and re-establishes the boundary after
a rebuild.

**Enforcement.** An ordinary process writing a protected file can receive `PermissionError`.
Removing or renaming an entry depends on permissions on its parent. Privileged processes and
platforms with different permission semantics can differ. A detected integrity violation is
reported as failed rather than completed; its diagnostic and effect depend on the detecting check
and stage retry policy. `chmod`-ing an area back to writable, running as root to bypass the bit, or
staging a writable copy over a sandbox link are violations of this rule and rule 2. The rule binds
the instruction as much as the shell: a prompt, document or script handing a session a writable path
into these areas breaks it as an `rm` would.
