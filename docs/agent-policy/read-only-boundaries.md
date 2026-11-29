# Read-only filesystem boundaries

## Rule 14.

**The read-only directories are a hard, OS-enforced boundary.** This file lists them exhaustively:
the directories whose write bit is UNSET (the operating system forbids the write, not a convention),
plus the root entry that must never be moved or removed.

The read-only directories (directories `r-xr-xr-x`, their files `r--r--r--`), exactly the set the
pipeline records as `EVIDENCE_DIRNAMES` and applies with `make_tree_readonly`:

* `<root>/non_revised/raw_data/`, `<root>/non_revised/human_review_feedback/` and
  `<root>/non_revised/llm_review_feedback/` — the canonical evidence areas of the root's pristine
  copy (`PRISTINE_DIR`). Only the areas the corpus actually carries exist; an `<area>.disabled` or
  `<area>.off` directory is inert and outside this list.
* The same names inside EVERY stage sandbox. Each is a SYMLINK to the canonical tree, so a write
  through the sandbox path writes the canonical file: treat the sandbox entry as the canonical path,
  never as a private copy.
* A staged `<sandbox>/feedback/original_submission/` copy (the reviewer-visible manuscript).
* `<root>` itself, as a directory entry. Its write bit stays SET — it is the working directory whose
  children change — but the entry is protected by the same prohibition: it is never deleted, renamed
  or moved while it is a root. Its mutable children (packages, published copies, `runs/`, reports)
  are outside this list and keep their own rules.

**Strict rule.** On those paths and on anything inside them, no write, modify, delete or move is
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
`ln -s` TO them. The pipeline itself may apply the read-only bit (`make_tree_readonly`) from
`setup`, from the pristine/sandbox materializers and from the journal staging: that is the ONE chmod
these paths accept, it only ever REMOVES write permission, and it re-establishes the boundary after
a rebuild.

**Enforcement.** The boundary is the filesystem, not a convention. The write bit is unset at setup
and re-applied after every rebuild, so a violating operation raises `PermissionError`/`OSError`
(`EACCES`) instead of succeeding; the recovery policy records it as a CRITICAL diagnostic and the
stage attempt fails, an exhausted retry budget fails the round (rule 13), and the task is reported
as failed rather than completed. `chmod`-ing an area back to writable, running as root to bypass the
bit, or staging a writable copy over a sandbox link are themselves violations of this rule and of
rule 2: a write into an evidence area is never acceptable, whether or not the filesystem would allow
it.

The rule binds the instruction as much as the shell: a prompt, a document or a script that hands a
session a writable path into one of these areas breaks it exactly as an `rm` would.
