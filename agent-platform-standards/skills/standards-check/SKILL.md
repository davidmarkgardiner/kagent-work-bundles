---
name: standards-check
description: Use when you add or change any file in this bundle, before committing. Runs the bundle checks and explains their findings.
---

# Standards check

## Run

From the repository root:

```bash
bash scripts/verify.sh                          # unit tests, then every check
python3 tools/check_bundle.py --only <check>    # one check while you fix it
```

`<check>` is one of `links`, `rules`, `skills`, `public-safety`, `layout` or `versions`, or a comma-separated list.

## Read a finding

Each finding is one line:

```text
<check>: <path>:<line>: <message>
```

`<check>` names the check that failed, `<path>` is relative to the checked root, and `<line>` is 1 when no line applies.
A `public-safety` message begins with its category. Matched values are shortened on purpose; open the file at that line.

Exit code 0 means clean, 1 means findings, and 2 means a usage or internal error. See
[docs/FACTORY.md](../../docs/FACTORY.md) for what each check does.

## Fix

Fix the content, then run `bash scripts/verify.sh` again until it exits 0. Never weaken a check or a test to pass.

Rules in the `SEC`, `ENC` and `MSH` areas need `Lab evidence`, and `MSH` rules also need `Applies to`.

The rules behind the findings:

- [PUB-001](../../rules/public-safety.md): nothing private in the repository; use `<UPPER_SNAKE_CASE>` placeholders.
- [SEC-001](../../rules/security.md): a secret appears only as a reference to a secret store.
- [REP-001](../../rules/repository.md): the format of a skill.
