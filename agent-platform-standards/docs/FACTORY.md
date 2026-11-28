# Running the bundle checks

Specialist for this file: Kubernetes security and encryption.

## How to run

All commands run from the repository root, offline, with Python 3.11 or later and the standard library only.

```bash
bash scripts/verify.sh                                  # unit tests, then the checker
python3 tools/check_bundle.py                           # every check over the repository
python3 tools/check_bundle.py --only links,rules        # some checks only
python3 tools/check_bundle.py --root <DIR>              # check another tree
python3 tools/check_bundle.py --denylist <FILE>         # add local forbidden terms
```

`--only` takes one name or a comma-separated list of `links`, `rules`, `skills`, `public-safety`, `layout`, `versions`,
`naming`, `schema`, `manifests`, `agent-map` and `kro`; all eleven run by default. `--root` defaults to the repository root (the parent of `tools/`).

Use the [public export procedure](EXPORT.md) to stage and scan the publishable subset. The shipped
`./verify-bundle.sh` checks its inventory and hashes and runs the offline verification suite.

The source checkout's `factory/checks.sh` runs `scripts/verify.sh` and then `git diff --check`, so a factory gate reaches these checks.

## Exit codes and output

| Exit code | Meaning |
| --- | --- |
| 0 | Clean |
| 1 | At least one finding |
| 2 | Usage or internal error: unknown or empty `--only` value, bad `--root`, unreadable denylist, unexpected failure |

Each finding is one line, `<check>: <relpath>:<line>: <message>`, with line 1 when no line applies (the MAP-004 line of
the [`agent-map` check](#agent-map) has no `:<line>`). A `public-safety` message begins with its category. The last line is `check_bundle: OK (<n> files, <n> links, <n> rules, <n> skills)` or
`check_bundle: <n> findings`. A count is 0 when its check was not selected. When `public-safety` runs without a denylist,
the last line also says so.

A matched value is never printed in full: at most its first 4 characters, followed by an ellipsis. The same redaction
applies to paths and link targets that other checks echo.

## What is walked

The checker walks the file system under the root and does not call git, so untracked files are checked too. It skips:

- at any depth: `.git`, `__pycache__`, `.venv`, `venv`, `node_modules`, `site`;
- at the root only: `factory`, `.agents`, `.claude`, `.worktrees`, `tests/fixtures`, `build`;
- binary files (a NUL byte in the first 8 KiB).

Text is read as UTF-8 and undecodable bytes are replaced. A symbolic link is followed only when it points to a file
inside the root. Otherwise the stored link target is scanned as text, and nothing outside the root is read.
`layout` and `versions` look up their named paths directly; a path that resolves outside the root counts as missing.

## What each check does

### links

Checks inline links, images and reference definitions in `*.md` files. A relative target must exist and stay inside the
root, and an anchor must match a heading slug in the target Markdown file (GitHub style, with `-1`, `-2` for repeats).
Code fences and inline code are ignored. Targets with a URL scheme are counted and never fetched.

### rules

Reads `rules/*.md` (except `rules/README.md`) and `naming/CONVENTION.md`. Every `##` heading must be `## <ID>: <title>`, where the ID is 2 to 5
capital letters, a hyphen and 3 digits. Each rule needs the bullets `- **<Field>:** <value>` for `MUST`, `Check`,
`Status`, `Source` and `Specialist`; `Why` is optional. In `naming/CONVENTION.md`, `Good`, `Bad`, `Why` and `Approval` are
also required, and the checker accepts `PROPOSED` or `APPROVED` for `Approval`. Each bullet is one line. Findings: duplicate or malformed ID, any
other `##` heading, missing or empty field, an invalid `Approval` in the convention, a `MUST` value without the word MUST, a `Status` outside
`upstream-recommended`, `lab-proven` and `work-unverified`, a `Source` without an https URL or a `YYYY-MM-DD` date, a
backticked `tools/` path in `Check` that does not exist, and a rule ID absent from `rules/README.md`.

David approved the naming convention on 27 Nov 2026. All committed NAM rules carry `Approval: APPROVED`.

It also checks the evidence fields, against the [specialist list](../rules/README.md#specialists). Findings:

- `Specialist` names no listed specialist.
- `Check` names no backticked `tools/` path and no `Reviewer: <specialist>`.
- `Status` has `lab-proven` without `work-unverified`.
- A `SEC`, `ENC` or `MSH` rule whose `Lab evidence` is missing or empty, or starts with neither `proven:` nor `not proven:`.
- `proven:` evidence without `lab-proven` in `Status`, without an https URL, without a commit (7 to 40 of `0-9a-f`) outside
  the URL, or without a `YYYY-MM-DD` date outside the URL. Each is reported. Only the shape is checked, not that the commit
  exists.
- `not proven:` evidence with `lab-proven` in `Status`.
- An `MSH` rule whose `Applies to` is missing or empty, or is not exactly `AKS Istio add-on`, `open-source Istio` or `both`.

### skills

Reads `skills/<dir>/SKILL.md`. The file starts with front matter between two `---` lines holding single-line `name` and
`description` values. `name` equals the directory name, is 1 to 64 lowercase letters, digits and single hyphens, and has
no leading or trailing hyphen. `description` is 1 to 1024 characters and contains "Use when". The body cites at least one
rule ID, and every cited ID exists. Any text shaped like a rule ID counts as a citation.

The format comes from the [Agent Skills specification](https://agentskills.io/specification), repository
`agentskills/agentskills` commit `83021e2be457` (2026-11-04), checked 2026-11-26. It requires `name` (1 to 64
characters, lowercase letters, digits and hyphens, no leading, trailing or double hyphen, matching the parent directory)
and `description` (1 to 1024 characters, saying what the skill does and when to use it). The trigger wording and the rule
citation are rules of this bundle, not of the specification.

### public-safety

Scans every line of every walked text file. There is no inline allow marker.

| Category | Fails on | Allowed |
| --- | --- | --- |
| `secret` | Private-key headers; common provider token shapes (AWS, GitHub, Slack, Google, `sk-` keys, JWTs, Azure account and shared-access keys); a credential-named key assigned a literal of 8 or more characters; a Kubernetes Secret with literal `data` or `stringData` | Placeholder values |
| `hostname` | Names whose last label is `internal`, `corp`, `lan`, `intranet`, `private`, `localdomain` or `local`, or under `home.arpa`; tenant-specific Azure and AWS service names, and any name with a `privatelink` label | `cluster.local` service names, `example.com`, `example.org`, `example.net`, names ending `.example`, `.test`, `.invalid` |
| `ip-address` | Any IPv4 or IPv6 address, private ranges and CIDR notation included | `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`, `127.0.0.1`, `0.0.0.0`, `2001:db8::/32`, `::1`, `::` |
| `tenant-id` | Any GUID | The all-zero GUID |
| `denylist` | Terms from your local denylist, matched without regard to case | Planning inputs, see below |

A placeholder value starts with `<`, `${`, `{{` or `$(`, or is `REPLACE_ME`, `CHANGEME`, `REDACTED` or `***` in any
case. Write environment values as `<UPPER_SNAKE_CASE>` placeholders. A tenant-specific cloud name is accepted when a
placeholder ending in `>` or `}` comes straight before it, for example `<ACR_NAME>.azurecr.io`.

Kubernetes Secrets are looked for in `.yaml` and `.yml` documents and in fenced `yaml` or `yml` blocks in Markdown. The
reading is line based, without a YAML library: a block scalar or an empty value counts as a literal. It is a safety net,
not a YAML parser, so anchors, merge keys and templated manifests still need a reviewer.

Sources for the allowed ranges:

- IPv4 documentation ranges: [RFC 5737](https://www.rfc-editor.org/rfc/rfc5737), not fetched: rfc-editor.org could not be reached from the planning host on 2026-11-26
- IPv6 documentation range: [RFC 3849](https://www.rfc-editor.org/rfc/rfc3849), not fetched: rfc-editor.org could not be reached from the planning host on 2026-11-26
- Example domains: [RFC 2606](https://www.rfc-editor.org/rfc/rfc2606), not fetched: rfc-editor.org could not be reached from the planning host on 2026-11-26
- `home.arpa`: [RFC 8375](https://www.rfc-editor.org/rfc/rfc8375), not fetched: rfc-editor.org could not be reached from the planning host on 2026-11-26

### layout

Fails once for each of these paths that is absent: `AGENTS.md`, `BUNDLE.md`, `rules/README.md`, `skills/`,
`naming/README.md`, `templates/README.md`, `tools/README.md`, `docs/FACTORY.md`, `docs/DECISIONS.md` and
`versions.lock.json`. `skills/` must be a directory and the others files.

It also fails when `AGENTS.md` has no link to `BUNDLE.md`, and once for each of the other eight paths (all but
`AGENTS.md` and `BUNDLE.md`) that `BUNDLE.md` does not link to. A path written in inline code or a code fence is not a
link. When `AGENTS.md` or `BUNDLE.md` is absent, only the missing path is reported for it.

### versions

Reads `versions.lock.json` and adds nothing when the file is absent (`layout` reports that). The top level is an object
with `checked` and `components`, and `components` is an object of objects. Each component needs the strings `version`,
`latest_stable`, `released`, `source`, `checked` and `reason`; other keys such as `notes` are allowed. Findings: invalid
JSON, a wrong shape, a missing key or non-string field, a `released` or `checked` value that is not `YYYY-MM-DD` (the
format only, not whether the date exists), a `source` that does not start with `https://`, and a `version` that differs
from `latest_stable` while `reason` is empty. `reason` is always required and may be `""` when the two are equal.
A finding about a component ends with its name, redacted like other echoed text.

### naming

Runs the naming check below on the walked `*.yaml` and `*.yml` files that have a line matching `^kind:\s*\S`, and on
each `examples/gitops/skills/<dir>/SKILL.md`.

### schema

Runs the [schema check](#schema-check) on every `*.yaml` and `*.yml` file under `templates/`.

### manifests

Runs the [manifest check](#manifest-check) on each directory directly under `templates/` that holds YAML, as one set.

## Naming check

The rule text (NAM-001 to NAM-011) lives in [naming/CONVENTION.md](../naming/CONVENTION.md).

```bash
python3 tools/check_naming.py [--denylist <FILE>] <PATH>...   # files or directories
python3 tools/check_bundle.py --only naming                   # the gate, over the repository
```

A directory is walked for `*.yaml`, `*.yml` and GitOps skill files, skipping `.git` and `.worktrees` below it. Directory
links are not followed, and file links that leave the directory and non-regular files are skipped. Each finding is one
line, sorted by path then line:

`naming: <path>:<line>: <RULE-ID>: <kind> <field> "<name>": <reason>`

`<path>` is the file as given, or relative to the walked directory (root-relative in the gate). A missing namespace is
reported at the `metadata:` line (the document's first line without one) with the name `""`. Denylist terms and values
that look like secrets, hosts or addresses are redacted, and very long values are cut to a short preview.

| Exit code | `check_naming.py` |
| --- | --- |
| 0 | Clean, no output |
| 1 | At least one finding |
| 2 | Usage error, unreadable or non-UTF-8 file, or unsupported YAML |

Exit 2 messages go to stderr, for example `naming: <path>:<line>: unsupported YAML: <construct>`, and the first such
file stops the run. In the gate, unsupported YAML is instead a `naming` finding (exit 1) and the other files are still
checked. A non-UTF-8 file reaching the naming check is likewise a `naming` file-level finding there (exit 1,
`naming: <path>: unreadable file (<exception class>)`), and the other files are still checked.

Only documents that are mappings with `apiVersion` and `kind` are checked; `kind: List` items are not unwrapped, apart
from their secret references. A manifest value that is exactly an `<UPPER_SNAKE_CASE>` placeholder is skipped by every
rule (GitOps skill names differ, below), and block scalar names are never checked. NAM-011 is the exception: it rejects
every set `Gateway` listener `hostname` and `HTTPRoute` `hostnames` entry that is not the literal
`uk8s-<ENV>.<GATEWAY_DNS_SUFFIX>`, placeholders, empty values and block scalars included, and echoes only a short
preview of a rejected value.

A file whose absolute path ends in `examples/gitops/skills/<dir>/SKILL.md` is a platform GitOps skill: NAM-001 and
NAM-010 apply to `<dir>` (field `directory`, line 1) and to the front-matter `name`, referenced or not. For these two
values only an empty or absent value is skipped; a placeholder-shaped value fails NAM-001. The bundle's own skills under
`skills/` stay under REP-001.

### YAML subset

Read: `---` and `...` markers; full-line and trailing comments; block mappings with plain keys; block sequences,
including `- key: value` items and sequences at their parent key's column; plain, single-quoted and double-quoted
single-line scalars; block scalars `|`, `|-`, `>`, `>-`; `[]`, `{}` and single-line flow sequences of scalars. Every
scalar is a string.

Refused: anchors, aliases, tags, `%` directives, `?` complex keys, flow mappings with content, multi-line flow
collections and quoted or plain scalars, tabs in indentation, duplicate keys, and anything else outside the list above
(for example quoted keys, merge keys, other block headers, nested flow collections, `- - x`, content after `---`,
control characters, more than 100 levels of nesting).

### Adding a naming case

1. Create `tests/fixtures/naming/bad/<case>/manifest.yaml`, valid apart from one defect.
2. Add `EXPECT`: the rule ID on line 1 and a substring of the finding on line 2.
3. Add the case name to the list in `tests/test_check_naming.py`, which fails when the two differ.
4. Keep `tests/fixtures/naming/good/` silent and run `bash scripts/verify.sh`.

## Schema check

The rule text (MAN-001) lives in [rules/manifests.md](../rules/manifests.md), and the schemas with their provenance in
[schemas/README.md](../schemas/README.md). Specialists: kagent, Substrate and agentgateway; Agent-friendly repository.

```bash
python3 tools/check_schema.py <PATH>...        # files or directories
python3 tools/check_bundle.py --only schema    # the gate, over templates/
```

Both vendored `schemas/*-v1.0.1.json` files are found next to the script, never from the working directory or `--root`.
Values that look like secrets, hosts or addresses and denylist terms are redacted; the denylist is the file named by
`APS_DENYLIST` or the default file ([the denylist](#the-denylist)), and in the gate also `--denylist`.

**CEL rules are not evaluated.** `x-kubernetes-validations` stays with the reviewer.

### Finding format and exit codes

One line per finding, sorted by path then line:

`schema: <path>:<line>: MAN-001: <apiVersion> <kind> <metadata.name>: <field path>: <reason>`

A field path uses dots and `[index]`, for example `spec.template.inline.tools[0].mcp.tools`. A missing or non-string
`kind` or name prints `-`. The line is that of the offending node; for an unknown field, of its key; for a missing
required key, of the mapping that lacks it.

| Exit code | `check_schema.py` |
| --- | --- |
| 0 | Clean, no output |
| 1 | At least one finding |
| 2 | Usage error, unreadable or non-UTF-8 file, unsupported YAML, a vendored schema that cannot be loaded, or an unexpected error |

Exit 2 messages go to stderr with the prefix `schema:`, and the first bad file stops the run. The reader and its
[YAML subset](#yaml-subset) are those of the naming check.

### Scope

A document whose `apiVersion` group is exactly `api.kagent.dev` or `ate.dev` is validated (a block scalar counts, and so
does the group written without a version). Every other document, and every document without `apiVersion`, is skipped. An
in-scope document without a string `kind` is a finding. A group, version and kind that the vendored schemas do not hold is
reported as `no schema for ...` and nothing else in that document is checked.

`metadata` must be present and a mapping and is otherwise not checked (it is Kubernetes ObjectMeta). `apiVersion` and
`kind` are checked by the lookup. Every other root key is validated against the version's `openAPIV3Schema`.

### Typed scalars

As in the YAML 1.2 core schema, a plain, unquoted, non-block scalar is a boolean (`true`, `false`), an integer
(`[-+]?[0-9]+`), a number (`[-+]?([0-9]+\.[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?`) or null (`null`, `~`, empty). Anything
else, and every quoted or block scalar, is a string. An integer of more than 1000 characters is a finding.

### Keywords

| Keyword | Check |
| --- | --- |
| `type` | `object`, `array`, `string`, `boolean`, `integer`, `number` (integer or number). Null fails. A node of the wrong type gets that one finding and is not checked further |
| `x-kubernetes-int-or-string` | An integer or a string |
| `required` | Each key present |
| `properties`, `additionalProperties` | A key outside `properties` is validated against the `additionalProperties` schema, else it is an `unknown field` |
| `x-kubernetes-preserve-unknown-fields` | Undeclared keys are allowed, and nothing below them is checked |
| `items`, `minItems`, `maxItems`, `maxProperties` | Each element, and the counts |
| `x-kubernetes-list-type` | `set`: scalar elements unique by text; `map`, `atomic`: no check |
| `enum` | The scalar's text equals one entry |
| `pattern` | A search, as in Kubernetes. `[:space:]` in a bracket expression becomes `\s` (ASCII), and `$` outside one matches only at the very end |
| `minLength`, `maxLength` | Characters of a string; a value over `maxLength` is not also pattern-matched |
| `minimum`, `maximum` | Inclusive, for numbers |
| `format` | `int32`, `int64`: signed range; `date-time`: `datetime.fromisoformat` after a trailing `Z` becomes `+00:00`; others: no check |
| `anyOf` | At least one branch; otherwise the first branch's findings |
| `default`, `x-kubernetes-list-map-keys`, `x-kubernetes-map-type`, `x-kubernetes-validations` | No check |

### Placeholders

A string that is entirely an `<UPPER_SNAKE_CASE>` placeholder satisfies `pattern`, `format`, `minLength` and
`maxLength`. It never satisfies `enum`, and it is a string, so it never satisfies a non-string type.

### Directories and links

On the command line a directory is walked as in the naming check, but for `*.yaml` and `*.yml` only (GitOps skill files
are not read): `.git` and `.worktrees` skipped, directory links not followed, and file links that leave the directory and
non-regular files skipped without a message. A directory with no YAML is clean.

The gate walks `templates/` itself, binary-looking files included, and passes when there is no YAML. A file link that
resolves to a regular file inside the root is validated. Anything else that would go unvalidated is a finding,
`schema: <relpath>:1: MAN-001: not validated: <reason>`: `templates/` or a directory under it being a symbolic link, a
YAML-named link that is broken or leaves the root, and a YAML-named non-regular file. Nothing outside the root is opened
or listed. Unsupported YAML is a finding there (exit 1) and the other files are still checked; an unreadable or non-UTF-8
file is exit 2.

### Known limits

- CEL rules are not evaluated.
- Only the lowercase `true`, `false` and `null` spellings are typed. Forms such as `True`, `yes`, `0x1A` or `1e3` are
  strings here, while a cluster's YAML reader may type them differently.
- A block scalar's value is the reader's text: lines joined, with no folding or final newline.
- `date-time` accepts whatever `fromisoformat` accepts, which is looser than RFC 3339.
- `x-kubernetes-list-type: map` key uniqueness, `metadata` contents and `kind: List` items are not checked.
- There is no file-size cap.

### Adding a schema case

1. Create `tests/fixtures/schema/bad/<case>/manifest.yaml`, valid apart from one defect.
2. Add `EXPECT`: `MAN-001` on line 1 and a substring of the finding on line 2.
3. Add the case name to the list in `tests/test_check_schema.py`, which fails when the two differ.
4. Keep `tests/fixtures/schema/good/` silent and run `bash scripts/verify.sh`.

## Manifest check

The rule texts are in [rules/security.md](../rules/security.md), [rules/istio.md](../rules/istio.md),
[rules/encryption.md](../rules/encryption.md) and [rules/manifests.md](../rules/manifests.md). Specialists: Kubernetes security and encryption; Istio and mesh; GitOps and
naming; Agent-friendly repository.

```bash
python3 tools/check_manifests.py <DIR>...         # each DIR is one agent set
python3 tools/check_bundle.py --only manifests    # the gate, over templates/<name>/
```

A set is every `*.yaml` and `*.yml` entry directly in DIR, hidden files included, not recursive. A document without
string `apiVersion` and `kind` is skipped. Kinds are matched by group and kind at any version. This is not a schema check:
run the [schema check](#schema-check) too.

### Manifest findings and exit codes

`manifests: <path>:<line>: <RULE-ID>: <kind> <metadata.name>: <reason>`

Sorted by path then line. A missing name prints `-`. A required document that is absent, or a wrong Namespace count, is
reported as `manifests: <DIR>:1: <RULE-ID>: <required kind> -: <reason>`. Env values, header values and origins are never
printed; other file text and paths are redacted as in the other checks.

| Exit code | `check_manifests.py` |
| --- | --- |
| 0 | Clean, no output |
| 1 | At least one finding |
| 2 | Usage error, DIR not a readable directory, unreadable or non-UTF-8 file, unsupported YAML, a vendored schema that cannot be loaded, or an unexpected error |

Exit 2 messages go to stderr with the prefix `manifests:`; the first error stops the run and no findings are printed.

### Rules checked

The set's namespace is the name of its one core `Namespace`. With none or several, the checks that need it are skipped.

| Rule | What is checked |
| --- | --- |
| MAN-002 | `metadata.name`, `metadata.namespace` on namespaced kinds, and the `app.kubernetes.io/name` and `part-of` labels |
| MAN-003 | One Namespace; everything in it; Agent, AgentTemplate and Harness references resolve inside the set; no duplicate documents |
| SEC-001 | No core `Secret` |
| SEC-002 | Every MCP binding names its tools, with no `*` |
| SEC-004 | No credential-like env name, literal credential header, `azureAdToken` or credential default header |
| SEC-006 | A default-deny NetworkPolicy; every rule names its peers by namespace selector, no `ipBlock`; EgressPolicy origins are placeholders |
| SEC-010 | Namespace enforces `restricted` Pod Security |
| SEC-003 | An `AgentgatewayPolicy` in the set does not use `Deny` for MCP authorization |
| SEC-005 | An `AgentgatewayPolicy` in the set has no inline `spec.backend.auth.key` |
| SEC-008 | An `AgentgatewayPolicy` in the set has no `Optional` or `Permissive` JWT mode |
| SEC-011 | No RBAC wildcard, `escalate`, `bind` or `impersonate`; no binding to `cluster-admin`; no Secret reads, `serviceaccounts/token` creation, pod exec or attach, `nodes/proxy`, CSR approval or webhook configuration writes |
| SEC-012 | No `tokenPassthrough: true` on a ModelConfig or RemoteMCPServer |
| SEC-013 | WorkerPool `workerImage` is a placeholder or a `@sha256:` digest |
| SEC-018 | No Role writes kagent, Substrate or agentgateway configuration |
| ENC-009 | No `tls.disableVerify: true` on a ModelConfig or RemoteMCPServer |
| MSH-001 | A namespace-wide STRICT PeerAuthentication, no other namespace-wide mode, no `PERMISSIVE` or `DISABLE` anywhere |
| MSH-002 | An allow-nothing AuthorizationPolicy; no negative source match in an allow policy |
| MSH-003 | Every allow rule has `from` with exact principals |
| MSH-004 | No ambient or waypoint label |
| MSH-005 | Namespace has `istio.io/rev` and no `istio-injection` |
| MSH-009 | A RequestAuthentication needs an allow AuthorizationPolicy whose source names `requestPrincipals` |
| MSH-010 | A DestinationRule with TLS mode `SIMPLE` or `MUTUAL` sets `caCertificates` or `credentialName` and `subjectAltNames`, and no `insecureSkipVerify` |

An allow policy is any whose `action` is not `DENY`, `AUDIT` or `CUSTOM`. A value of the wrong type in a core, RBAC or
Istio field that these rules read is reported, not passed.

### Links, lists and the gate

On the command line a link to a regular file inside DIR is read. A broken link, a link leaving DIR or a YAML-named entry
that is not a regular file is an unreadable file. A document whose `kind` ends in `List`, or that has a top-level `items`
list, is `unsupported YAML: list document`, because `kubectl` would unwrap it.

The gate passes when no directory under `templates/` holds YAML. `templates/` or a directory directly under it being a
symbolic link, and a YAML-named entry that is broken, leaves the root or is not a regular file, are findings
(`MAN-003: not checked: <reason>`). Unsupported YAML is a finding (exit 1): that set's other rules are not reported and
the other sets are still checked. An unreadable or non-UTF-8 file is exit 2.

### Known limits of the manifest check

- Other files (JSON and upper-case extensions included) and subdirectories of a set are not read. YAML directly in
  `templates/` or more than one level down is not a set.
- SandboxTemplate `egressPolicyRefs` and `workerPoolRef` are not resolved.
- **Checker only.** The manifest check treats a PeerAuthentication as namespace-wide only if it is in the set's namespace and has no `spec.selector` key. Even an empty selector key excludes it from that classification. The check does not inspect the policy's object name.
- **Istio sidecar selection (source-confirmed).** Istio 1.31.4 treats policies with absent or empty selectors as namespace-wide outside the mesh root namespace, where they receive separate mesh-wide treatment. Among applicable namespace-wide policies, the oldest by creation timestamp is selected regardless of object name. Sources: [PeerAuthentication API](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L135-L146) and [sidecar policy applier](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L369-L420), checked 2026-11-27; specialist: Istio and mesh.
- **Evidence limits.** Effective policy and actual workload mTLS are `unverified-runtime`: a checker pass is not runtime evidence. The work cluster is `work-unverified`. Nothing here establishes ambient behaviour.
- Negative matches in `to` or `when`, ClusterRole aggregation, RBAC `nonResourceURLs`, other policy kinds that can widen
  traffic (vendor network policies, ServiceEntry), Pod Security exemptions and URL targets are left to the reviewer.
- Peer selectors may still be broad.
- Wrong types in kagent and Substrate fields that no rule reads are left to the schema check.
- RBAC sensitive-resource and agent-configuration findings (SEC-011, SEC-018) match resource names in a rule whatever
  its `apiGroups`. AgentgatewayPolicy, RequestAuthentication and DestinationRule rules see only documents in the set;
  gateway-namespace policies are the reviewer's.

### Adding a manifest case

1. Create `tests/fixtures/manifests/bad/<case>/` with the YAML files that replace same-named files of a copy of
   `templates/agent/`, or add new ones, with one defect. A replacing file keeps the file's other documents.
2. To remove template files, add `DELETE`, one file name per line.
3. Add `EXPECT`: the rule ID on line 1 and a substring of the finding on line 2. Every finding must carry that rule ID.
4. Add the case to the list in `tests/test_check_manifests.py` (which also pins the count), then run
   `bash scripts/verify.sh`.

## Agent map

`tools/agent-map/agent_map.py` maps the agents committed in a GitOps directory ([rules MAP](../rules/map.md)).

```bash
python3 tools/agent-map/agent_map.py GITOPS_DIR [--out OUT_DIR]
python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map   # regenerate the committed map
python3 tools/agent-map/screenshot.py docs/agent-map/index.html docs/agent-map   # then its screenshots
```

Exit 0 when clean, 1 on findings, 2 on a usage error, missing directory, unreadable file, unsupported YAML or unwritable
output. `--out` writes `agent-map.json` and `index.html` only on exit 0; otherwise nothing is written or changed. A finding is one line on
stderr, `agent-map: <path>:<line>: <RULE-ID>: <kind> <namespace>/<name>: <reason>`, sorted by path then line.

| Rule | Reference or value checked |
| --- | --- |
| MAP-001 | `template.ref.name`, `modelConfig.name` (and that an Agent has one), `tools[].mcp.server.name`, `tools[].subAgent.templateRef.name` |
| MAP-002 | `skills[].source.path`, the `SKILL.md` under it and its front-matter `name`; any `plugins[]` entry |
| MAP-003 | the `agent-map/tools` annotation of every RemoteMCPServer; each `tools[].mcp.tools[]` name |
| MAP-004 | `docs/agent-map/agent-map.json` and `index.html` against a fresh generation from `examples/gitops/` |
| MAP-005 | the page's escaping, palette and contrast (tests), and `screenshots.json` against the committed page |

The annotation lists the server's tool names, comma-separated: `agent-map/tools: add_ticket_note,close_ticket,get_ticket`.

The JSON (`"schema": "agent-map/v1"`) has `agents` (name, namespace, description, source, template, model, skills,
toolServers, grants, subAgents), `skills` and `toolServers` (both with `usedBy`). It is sorted and deterministic, with
relative paths and no timestamp. The full shape and every reason are in
[`tools/agent-map/README.md`](../tools/agent-map/README.md).

A SecureAgent or ClassicSecureAgent owner request in the GitOps path is rendered with the RGD in `rgd/` that defines its
kind, and its kagent objects are mapped as if committed, each pointing at the request (`instance` in the JSON). A rejected
request is a KRO-007 finding. The 0.9 kinds of a ClassicSecureAgent are not mapped (the map reads `api.kagent.dev` only).

The `agent-map` check in `tools/check_bundle.py` generates in memory from `examples/gitops/` (any finding fails, and the
comparison waits until they are fixed), compares the results byte for byte with `docs/agent-map/agent-map.json` and
`index.html` (rendered for `docs/agent-map/`), then runs the generator on `templates/`. It writes nothing. A difference, a missing committed file, or a committed file without the
example is:

```text
agent-map: docs/agent-map/agent-map.json: MAP-004: stale, run python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map
```

(`index.html` gives the same line with its own path.) When the committed `index.html` exists and `screenshots.json` does
not record its SHA-256, the check also reports:

```text
agent-map: docs/agent-map/screenshots.json: MAP-005: screenshots are stale, run python3 tools/agent-map/screenshot.py docs/agent-map/index.html docs/agent-map
```

PNG files hold NUL bytes, so the text scans treat them as binary.

### The page and its screenshots

The page is static and escaped, with the deck palette in light and dark
([details](../tools/agent-map/README.md#the-page)). `screenshot.py PAGE OUT_DIR` needs Chromium: `$AGENT_MAP_CHROMIUM`
when set, else `chromium` on `PATH`. The version used is 155.0.8059.84 (S13). The tests run it, so without Chromium the
gate fails; the render test is never skipped. After any change to the page, regenerate both, then open the two PNGs and
check readability, the correct scheme, red, white and black in light, neutral surfaces in dark and an unclipped header
([how](../tools/agent-map/README.md#regenerating-the-committed-map)). The perspectives this work needs are Documentation
and visual design, Kubernetes security and encryption, and Agent-friendly repository.

### Adding a map case

1. Create `tests/fixtures/agent-map/bad/<case>/` with files, at paths relative to the GitOps root, that replace or add
   files in a temporary copy of `examples/gitops/`, with exactly one defect.
2. To remove files, add `DELETE`, one relative path per line.
3. Add `EXPECT`: the rule ID on line 1 and a substring of the finding on line 2. Every finding must carry that rule ID.
4. Add the case to the list in `tests/test_agent_map.py`, then run `bash scripts/verify.sh`.

## Live map

`tools/agent-map/live_map.py` reads Agent, SandboxAgent, AgentTemplate, ModelConfig, RemoteMCPServer, HTTPRoute,
AgentgatewayPolicy, AuthorizationPolicy and RequestAuthentication objects with `kubectl get` and writes
`live-map.json` and `live.html`, with every agent and tool server marked match, missing, extra or drifted
([MAP-006](../rules/map.md#map-006-the-live-map-is-read-only-and-marks-every-difference)). Exit 0 when all match, 1 on a
difference, 2 on an error. Options, resources and the comparison are in
[the live map section](../tools/agent-map/README.md#live-map). **Live mode is untested**: `tests/test_live_map.py` runs it
only against the stub kubectl in `tests/fixtures/agent-map/live/`, and regenerates the committed
[`docs/agent-map/live/`](agent-map/live/README.md) to compare it byte for byte, and checks that `screenshots.json` there
records the page's SHA-256. After a page change, regenerate both with the commands in that README and look at the PNGs.

## Connection graph

[`tools/agent-map/graph.py`](../tools/agent-map/README.md#connection-graph) draws the agents, routes, JWT policies, skills,
tool servers, tools and model routes as one self-contained interactive page, with the declared and live views and an
optional traffic overlay ([MAP-008](../rules/map.md#map-008-the-connection-graph-is-self-contained-fails-on-a-dangling-reference-and-never-relies-on-colour-alone)).
It exits 1 and writes nothing on a dangling reference. `tests/test_agent_map_graph.py` checks the dangling-reference
failures, the structure, the page's CSP hash and escaping, the non-colour cues and keyboard attributes, and runs Chromium
to take light and dark screenshots and to check that the script runs, switches views and fills the side panel. It also
regenerates the committed [`docs/agent-map/graph/`](agent-map/graph/README.md) and compares it byte for byte.

## Gateway dashboard

[`dashboards/grafana/agent-gateway.json`](../dashboards/README.md) is a Grafana OSS dashboard of agentgateway v1.7.0
metrics: requests, 401 and 403 denials and latency per agent
([MAP-007](../rules/map.md#map-007-the-gateway-dashboard-uses-upstream-metric-names-and-a-datasource-variable)).
`tests/test_dashboard.py` checks its schema version, datasource variable, metric names and labels. It is
work-unverified: it has loaded in a local Grafana with no data, never against a gateway.
## kro check

The `kro` check in `tools/check_bundle.py` ([rules KRO](../rules/kro.md)) loads every `rgd/*.yaml` with the offline
renderer [`tools/kro/render.py`](../tools/kro/README.md) and fails one that uses anything outside the renderable subset
(KRO-008). It then renders every owner request under `examples/` (a YAML file with an `apiVersion: kro.run/...` line)
with the RGD that defines its kind: a rejected request gives one KRO-007 finding per problem, and each rendered set is
written to a temporary directory and run through the naming, schema and manifest checks, each finding prefixed
`KRO-005: rendered <check>:`. Findings point at the owner request, line 1.

```text
kro: examples/gitops/secure-agents/hello.yaml:1: KRO-007: owner request rejected: spec.tools: Required value
kro: examples/gitops/secure-agents/hello.yaml:1: KRO-005: rendered manifests: MSH-001: PeerAuthentication uk8s-default: ...
```

The agent map renders owner requests in a GitOps path the same way (see [Agent map](#agent-map)).

## Review gate

`bash scripts/review-agent-change.sh BASE HEAD` reviews an agent change before merge (rules
[REV-001 to REV-007](../rules/review.md)); what it runs, its report and its limits are in [REVIEW-GATE.md](REVIEW-GATE.md).
It is not part of `check_bundle.py`: it needs two commits. `tests/test_review_gate.py` runs it on the GOOD and BAD
fixtures in `tests/fixtures/review/` inside a temporary copy of the bundle, so `bash scripts/verify.sh` covers it.

## Docs site

```bash
python3 tools/site/build_site.py                                   # build into build/site
python3 tools/site/build_site.py --gitops <DIR> --site-dir <DIR>   # map another GitOps path, write elsewhere
```

It needs `mkdocs` 1.6.1 with Material for MkDocs 9.8.2 (`APS_MKDOCS`, else `PATH`), pinned with hashes in
[`requirements-docs.txt`](../requirements-docs.txt). Exit codes: 0 built; 1 failed generation, refused directory, map
finding or failed MkDocs build; 2 missing or wrong MkDocs, or bad arguments. The strict build runs in
[`tests/test_site.py`](../tests/test_site.py) under `bash factory/checks.sh`, so a missing page or anchor fails the gate,
and so does a missing MkDocs. The page mapping, the link rewriting and how to add a page are in
[tools/site/README.md](../tools/site/README.md).

### CI on merge

`.github/workflows/docs.yml` (job `site`) and `.gitlab-ci.yml`
(job `docs-site`) run on a push to the default branch (`main` on GitHub), which is what a merge is, and on pull or merge
requests. GitHub also allows a manual run. Both run, in this order:

```bash
python -m pip install --require-hashes -r requirements-docs.txt
python3 tools/check_bundle.py
python3 tools/agent-map/agent_map.py examples/gitops --out docs/agent-map
git diff --exit-code -- docs/agent-map
python3 tools/site/build_site.py --site-dir site
```

The checker includes the map drift check (MAP-004), and the regeneration followed by `git diff` fails when the committed
map differs. The built `site/` is kept as an artifact for 14 days.

The jobs publish nothing: there is no Pages, deploy, release or registry step and no secret, and the GitHub token can
only read. Whether and where to publish the site is the owner's decision.

CI does not run the unit tests, so [`tests/test_ci.py`](../tests/test_ci.py), which checks both files and the pins, is
enforced by `bash factory/checks.sh` only. CI has no denylist file, so only the `public-safety` patterns apply there. No
run has happened on either platform: both CI files are `work-unverified`.

### Bumping an action

1. Read the commit the new release's tag points to, for example
   `gh api repos/actions/checkout/commits/<TAG> --jq .sha`.
2. Update together the full SHA and the tag comment in `.github/workflows/docs.yml`, and the action's entry in
   [`versions.lock.json`](../versions.lock.json): `version`, `latest_stable`, `released`, `source`, `checked` and the SHA
   in `notes`. `tests/test_ci.py` fails when the SHA or the tag differs between the two files.
3. Record the new version in [DECISIONS.md](DECISIONS.md) and run `bash factory/checks.sh`.

The Python version is pinned the same way: `python-version` in the GitHub file, the image tag in `.gitlab-ci.yml` and
`python-ci` in the lock must agree.

### Refreshing the hash lock

`requirements-docs.txt` is written by `uv pip compile --generate-hashes`; never edit its hashes by hand. Use the command
below. To refresh without moving a pin, give it the current versions; add `--upgrade` to let the indirect packages move
too, because `uv` otherwise keeps the versions already in the output file.

To move a pin: change the version in `requirements-docs.txt` by regenerating it (Python 3.11 or later, with hashes):

```bash
printf 'mkdocs==<VERSION>\nmkdocs-material==<VERSION>\n' | uv pip compile --generate-hashes --universal --python-version 3.11 - -o requirements-docs.txt
```

Then update [`versions.lock.json`](../versions.lock.json), `MKDOCS_VERSION`, `GENERATOR` and the exit-2 message in
`tools/site/build_site.py`, the same values in `tests/test_site.py`, and [DECISIONS.md](DECISIONS.md), and run
`bash factory/checks.sh`.

## The denylist

An employer name or an internal domain cannot be written into a public repository, not even as a pattern to look for.
Keep such terms in a local file and never commit it. One term per line; blank lines and lines starting with `#` are
ignored.

The checker uses the first of: `--denylist <FILE>`, the file named by the `APS_DENYLIST` environment variable, then
`~/.config/agent-platform-standards/denylist.txt` if it exists. A file named by the option or the variable that cannot be
read is an error (exit 2). Without any file the check goes on and the summary says so. A finding shows only the term's
position, as `denylist term #<n>`, counting terms and not file lines.

The `denylist` category alone skips the factory's planning inputs and reports at the root: `SPEC.md`, `GOAL.md`,
`VISION.md`, `REPORT.md`, `specs/`, `tasks/` and `milestones/`. They name the replica host and lab cluster on purpose.
Every other category still scans them.

## Adding a bad fixture

1. Create `tests/fixtures/bad/<case>/` holding the smallest tree that fails for one reason only. The test runs only the
   check named in `EXPECT`. A `layout` case therefore holds the full layout apart from its one defect (keep `skills/` in
   git with a `.gitkeep` file) and, like a `versions` case, must give exactly one finding.
2. Add a one-line `EXPECT` file with `<check>` or `public-safety:<category>`.
3. Add the case, its `EXPECT` value and a fragment of the expected message to `CASES` in `tests/test_check_bundle.py`.
   The test fails when the directories and that table differ.
4. Keep `tests/fixtures/good/` passing every check; its link, rule and skill counts are pinned in the test.
5. Run `bash scripts/verify.sh`.

Never commit a token-shaped value, even a fake one. Build it at run time from split fragments inside the test and write
it to a temporary directory. Test source is scanned too, so build internal host names, addresses and GUIDs the same way.

## Adding a check

Write a function that takes the context and returns the findings and a dictionary of counts, then add it to `CHECKS` in
`tools/check_bundle.py`.

### assurance matrix

`python3 -B tools/check_assurance.py` checks the rule matrix in [ASSURANCE.md](ASSURANCE.md)
using the bundle rule parser. Every rule in `rules/*.md` and the naming convention must have
one row. The row's status must match the rule. Its lab-proven permission must also match the
status and applicable evidence-field syntax. The check cannot authenticate citations or decide
whether a dated observation proves the claimed control.

`tests/test_assurance.py` checks the committed matrix and exercises missing rows and unsupported
status claims offline. The existing unit-test discovery in `scripts/verify.sh` runs it through
`bash factory/checks.sh`.
