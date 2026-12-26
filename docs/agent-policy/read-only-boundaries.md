# Read-only filesystem boundaries

## Rule 14.

**Protect evidence bytes and directory entries throughout the run.** The pipeline clears write
permissions on protected trees. The policy also protects the root directory entry.

On protected evidence files and directories the write bit is UNSET for owner, group and others
where the filesystem supports it. The helper skips symlinks and does not change their targets. Existing read and
execute bits are preserved. The protected paths are:

* `<root>/non-revised/raw-data/`, `<root>/non-revised/human-review-feedback/` and
  `<root>/non-revised/llm-review-feedback/` — the canonical evidence areas of the root's pristine
  copy (`PRISTINE_DIR`). Setup creates an absent documented evidence area EMPTY, so an empty
  canonical area may still exist and is protected; an `<area>.disabled` or `<area>.off` directory
  is inert and outside this list. A source's pre-rename `raw_data/` is
  renamed by `setup` inside the root's pristine copy; after setup the area exists only as
  `<root>/non-revised/raw-data/`, and no command or skill resolves the old spelling.
* The read-only author guideline carried in the pristine copy —
  `README-AUTHOR-PROVIDED-INSTRUCTION.xml` at the pristine root or in `raw-data/`,
  together with its documented legacy aliases. Setup creates the default template only when
  none exists and clears its write bits; a changed, added, symlinked or oversized copy is
  refused.
* Enabled evidence areas staged for a session. Where the materializer creates a symlink, it
  points to the canonical store. A staged copy or copy fallback has the same read-only contract.
* A staged `<sandbox>/feedback/original_submission/` copy (the reviewer-visible manuscript).
* `<root>` itself, as a directory entry. Its write bit stays SET — it is the working directory whose
  children change — but the entry is protected by policy: it is never deleted, renamed
  or moved while it is a root. Its mutable children (packages, published copies, `runs/`, reports)
  are outside this list and keep their own rules.

**Strict rule.** On the evidence paths and their contents, no write, modification, deletion or move is
allowed — not by a command, a stage script, a test, an agent session, a hook, a helper library or an
operator shortcut. The prohibition covers the directory entry itself as well as its contents: an
`rmdir`, a rename or a replace of the area is a violation even when the files would survive.

**Forbidden actions** — the list is illustrative, not exhaustive:

* delete or remove: `rm`, `rm -rf`, `rmdir`, `unlink`, `find … -delete`, `git clean`, `git rm`;
* move or rename: `mv`, `rename`, `shutil.move`, or any rename of the area or of an entry in it;
* write, append or truncate: `echo >`, `echo >>`, `>`, `tee`, `dd`, `truncate`, `sed -i`, `perl -i`,
  `cp` or `rsync` ONTO them, `Path.write_text`/`write_bytes`, `open(..., "w" | "a" | "x")`, a
  DOCX/XLSX save that targets a file there, or a stage writing its output into an evidence area;
* change metadata or mode: `chmod`, `chown`, `chgrp`, `setfacl`, `touch`, `cp -p`, `rsync -a`, or
  `ln -sf` over an entry;
* anything applied through a symlink, hard link or mount whose target is one of them — a link never
  launders this rule.

**Allowed actions.** Anything that only READS is permitted and must keep working: `ls`, `find`
(without a mutating action), `stat`, `file`, `cat`, `head`, `tail`, `wc`, `sort`, `uniq`, `grep`,
`awk`, `sha256sum`, opening a file read-only, copying FROM them to a writable destination, and
creating a symlink to them in an owned writable directory. The ONE sanctioned rename is `setup`'s
one-time migration of a source's pre-rename `raw_data/` to the canonical `raw-data/` while it
materializes the root's pristine copy: it leaves `--source` untouched, and no later command or
stage may repeat it. The orchestrator may remove its
own sandbox link during a rebuild without following it or modifying its target. The pipeline itself may apply the read-only bit (`make_tree_readonly`) from
`setup`, from the pristine/sandbox materializers and from the journal staging: that is the ONE chmod
these paths accept, it only ever REMOVES write permission, and it re-establishes the boundary after
a rebuild.

**Enforcement.** An ordinary process attempting to write a protected file can receive
`PermissionError`. Removing or renaming an entry depends on permissions on its parent.
Privileged processes and platforms with different permission semantics can behave differently.
A detected integrity violation must be reported as failed rather than completed. Its diagnostic
and effect on the round depend on the check that detected it and the stage's retry policy. `chmod`-ing an area back to writable, running as root to bypass the
bit, or staging a writable copy over a sandbox link are themselves violations of this rule and of
rule 2: a write into an evidence area is never acceptable, whether or not the filesystem would allow
it.

The rule binds the instruction as much as the shell: a prompt, a document or a script that hands a
session a writable path into one of these areas breaks it exactly as an `rm` would.
