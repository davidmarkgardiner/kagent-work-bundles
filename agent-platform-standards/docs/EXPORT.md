# Export the Agent Platform Standards bundle

Use a trusted source checkout with Bash and Python 3.11 or later. Choose a private output directory outside the checkout. If an approved denylist is available, supply its path as `PUBLIC_SAFETY_DENYLIST`. Keep the list outside the checkout. Put one literal term per line. Matching ignores case, blank lines and comment lines beginning with `#`. List the employer variants and internal domains or host patterns as literal strings. The exact terms DICE and UK8S are allowed as public product names. Include the source owner's personal GitHub handle and the observed lab node name. Set `PUBLIC_REPO_URL` to the intended public repository URL to populate the generated clone command.

```bash
bash scripts/export-bundle.sh "<OUT_DIR>"                                   # dry export: allowed, prints a warning
PUBLIC_SAFETY_DENYLIST="<PRIVATE_DENYLIST_PATH>" \
  bash scripts/export-bundle.sh --publish "<REVIEW_RECORD>" "<OUT_DIR>"      # publication staging
bash "<OUT_DIR>/agent-platform-standards/verify-bundle.sh"
```

A dry export without the denylist is allowed and prints a warning; it is not for publication. The `--publish` mode
(`tools/export_bundle.py publish`) refuses to run unless `PUBLIC_SAFETY_DENYLIST` names the approved private list and that list has at least one
effective term (not empty, not only comments, not only the public product names DICE and UK8S), and
`<REVIEW_RECORD>` is the screenshot review record described below, kept outside the source tree. A supplied unreadable file stops the export. The exporter stages the output privately and exposes `<OUT_DIR>/agent-platform-standards` after the scan passes. It refuses to replace an existing destination. It accepts only named top-level files and directories, excludes source controls and credential-shaped filenames, and refuses symlinks and special files in the copied paths. It removes the marked factory instructions from `AGENTS.md`. The export includes the live lab attack runner, its case inventory, supporting tests and committed evidence. Direct-run logs under `docs/direct-runs/` stay in the source checkout.

The verifier compares the complete file inventory and contents against `SHA256SUMS`, rechecks public safety and runs all bundle checks plus the checker, naming convention, template and production-readiness unit tests. The selected tests need no browser, local listener or cluster. Source CI, factory and integration tests belong to `bash factory/checks.sh` in the source checkout.

Review the output before publishing. From a separate fresh clone of the public work-bundles repository, copy the verified folder to the repository root, run its verifier there and inspect the staged paths. Use the commands printed by the exporter to add the single folder in one commit and push normally when authorized. Exporting and verifying use local files only.

## Required publication step: screenshot disclosure review

The scan reads text, not pixels. Before `--publish`, a named reviewer opens every PNG the export ships (the eight
paths in `tools/export_bundle.py` `SCREENSHOTS`) at full size and confirms each item, or the publication stops:

- [ ] No real host name, domain, IP address outside the documentation ranges, cluster or context name other than the
      lab's placeholder-safe names.
- [ ] No employer, tenant, subscription, account or user name, e-mail address or avatar.
- [ ] No token, key, password, cookie, session id or credential-shaped string, including in a URL bar or terminal.
- [ ] No browser chrome, bookmarks, tabs, notifications or desktop elements showing anything outside the page.
- [ ] Every value matches what the committed text evidence already discloses (nothing new appears only in pixels).
- [ ] The source of each screenshot is approved for publication.

The review is bound to the pixels reviewed (Sol A7). The reviewer writes a record outside the source tree:

```text
reviewer: <REVIEWER>
date: <YYYY-MM-DD>
<sha256>  docs/agent-map/agent-map-dark.png
<sha256>  docs/screenshots/site-light.png
...one line per shipped screenshot, as sha256sum prints it from the repository root
```

At publish the exporter hashes every screenshot it staged and refuses (nothing is exposed) if one is missing from the
record, if any hash differs from the staged file, if the record lists a file that was not staged, or if the reviewer or
date is missing. Record the reviewer and date in the publication commit message too. A failed item means re-taking the
screenshot from the committed renderer, not editing pixels.

## Observed host names (PUB-001 rule applied)

Kubernetes DNS names under `svc.cluster.local` are allowed in evidence and docs only for this bundle's own `uk8s-*`
namespaces (its public naming convention) and `kube-dns.kube-system`; any other observed service or namespace name is
written as `<UPPER_SNAKE_CASE>` placeholders (for example `<KAGENT_CONTROLLER_SERVICE>.<KAGENT_NAMESPACE>.svc.cluster.local`),
and every other host or domain is a placeholder too. The export scan enforces this for `evidence/` and `docs/`. It also rejects the lab model gateway hostname in any exported text or path, including the short Service-and-namespace form.
`egress-mitm.ate.dev` in the team receipt is Substrate's own published certificate name, not an environment value.

## What the scan can detect

The export applies the existing [public-safety rules](FACTORY.md#public-safety) to all shipped text and paths, including source fixtures and tool directories the general walker skips. It adds kubeconfig shape and credential-field checks, bearer values, additional token formats and the supplied literal denylist. Findings give file and line with values redacted. Documentation addresses, local bind addresses and reserved example domains follow the checker’s existing rules.

The scan matches patterns. It can miss a name absent from the list, a hostname under an ordinary public suffix, an unrecognized credential format, encoded or split values, structured files the scanner cannot fully parse, and environment clues in screenshots. The eight bundled PNG paths admit only PNG data without ancillary chunks or trailing data. Review the pixels and evidence text for disclosure and confirm the source is approved for publication. SHA-256 checks detect differences from the supplied manifest. Establish trust in the manifest and folder through the publication commit or another trusted handoff.
