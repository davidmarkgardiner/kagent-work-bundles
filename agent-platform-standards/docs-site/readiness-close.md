# Close, review and promote

Use the [local comparison](production-readiness.md) first. Close consumes `gap-report.json` for a selected profile.
Use `scan.py --close-gaps` to include missing review scaffolds in the three-way classification. The default part 1
report still works for planning. Use the same optional denylist for both tools. Close compares the whole report with
fresh scanner output. In apply mode it compares it again against the copied committed target before adding any scaffold.

| Report class | Close behavior |
| --- | --- |
| `additive-safe` | Add the missing connection or mesh participation scaffold. Verify its exact staged content, a single-file addition, a clean staged diff check, and an offline rescan that clears exactly that scaffold gap. Commit separately for each addition. |
| `breaking` | Refuse the edit and return the owner, migration and rollback plan. Adding a new enforcing resource can still break existing traffic. |
| `needs-a-human` | List the owner and the required action, such as triage and rotation through the private security process. |

The default is plan-only. With `--dev-copy`, use a trusted local Git repository and a new destination outside its
checkout and any GitOps watch. Close copies the current committed revision, removes the copy's remote, and adds commits
on `readiness-dev` in that copy. The target can be a GitOps subtree. Start with an accounted-for working tree since
apply uses committed files. Keep the copy in the authorized workspace. Apply has two fixed Markdown actions, with
no target checks, hooks, renderers or cluster clients. It leaves staged or committed work in the dev copy if a
later step fails.

Close writes JSON to stdout. Exit **0** means all reported gaps were handled within the local close boundary.
Exit **1** means pending additions in plan mode, refused breaking changes, or human work. An apply with exit 1 can
have valid dev commits. Exit **2** means the operation could not complete safely. Check `apply_incomplete` and any
recorded commits before retrying with fresh reports and a new copy. A scaffold starts an owner's review and its
presence records no evidence about the underlying control. Exit status covers only the offline close operation.

## Worked fixture examples

Run from the bundle root. Each version uses the shipped secure reference and deliberately binds its backend TLS
policy to a different Service. The mutation is confined to a disposable fixture.

```sh
(
set -eu
sandbox=$(mktemp -d)
for version in 0.9 1.0; do
    target="$sandbox/target-$version"
    output="$sandbox/report-$version"
    dev="$sandbox/dev-$version"
    mkdir "$output"
    cp -R "templates/secure-$version" "$target"
    python3 - "$target/gateway.yaml" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
text = path.read_text()
old = 'kind: Service\n      name: <AGENT_SERVICE_NAME>'
assert text.count(old) == 1
path.write_text(text.replace(old, 'kind: Service\n      name: <UNRELATED_SERVICE_NAME>'))
PY
    git -C "$target" init --template= -q
    git -C "$target" add .
    git -C "$target" -c user.name=Fixture -c user.email=fixture@example.org \
        commit --no-gpg-sign -qm 'Seed fixture'
    rc=0
    python3 tools/readiness/scan.py "$target" --close-gaps --out "$output" || rc=$?
    test "$rc" -eq 1
    rc=0
    python3 tools/readiness/close.py "$target" "$output/gap-report.json" --dev-copy "$dev" \
        > "$output/close-result.json" || rc=$?
    test "$rc" -eq 1
    cat "$output/close-result.json"
    git -C "$dev" log -2 --oneline
    rc=0
    python3 tools/readiness/scan.py "$dev" --close-gaps --out "$output" || rc=$?
    test "$rc" -eq 1
done
)
```

The 0.9.0 Deployment fixture selects `kagent-0.9` without Substrate. The 1.0.1 Harness and WorkerPool fixture selects
`kagent-1.0`. Both produce two documentation commits and keep the ENC-009 finding open. The offline proof also checks
the source remains unchanged, the copies have no remote and each commit adds exactly one file. Run
`python3 -B -m unittest discover -s tests -p test_readiness_close.py`.

### Analyst finding and promotion decision for the fixtures

| Severity and status | Evidence and impact | Pre-go-live action and owner |
| --- | --- | --- |
| Medium, work-unverified | In both fixtures, `gateway.yaml:1` begins the affected HTTPRoute. The Service targeted by the TLS policy differs from the route backend. Peer verification for the intended Service is unestablished in the declarations. | Network and application owners confirm the actual route and matching Service/port, agree the expected CA and peer identity, and obtain separate dev evidence of encrypted transport, peer validation, and rejection of plaintext. |
| Open, work-unverified | Both newly committed inventories have pending rows. Mesh participation and actual connection protections remain unknown. | Mesh and workload owners fill the checked-in scaffolds. Trace Deployment identities and workload mesh membership for 0.9.0, or actor identity, credential and egress boundaries plus mesh participation for 1.0.1. |

Hold promotion. Start with the version-specific dev checks and obtain the evidence called for in the
<a href="skills/production-readiness/SKILL.html">skill</a>. A release owner would restore the recorded last known-good
GitOps revision and exact artifacts if authorized dev checks fail. The fixtures have no deployed rollback revision.
Send the candidate and prior commit identifiers, findings, owners, unknowns and hold decision to David and the work
agent through the task handoff.

All fixture results are **work-unverified**. They establish automatic classification and refusal mechanics locally.
See the versioned sources in the skill and linked checklist for **upstream-recommended** controls and the original
scope of any **lab-proven** rules. The local workflow cannot prove cluster behavior, credential absence in built
images, runtime logs or delivery, or effective authentication, authorization or transport.
