"""s7-fix2: the sidecar PeerAuthentication scope note agrees across the template, the skill and the GitOps example.

Offline text checks only. They show what the documents say, not how any workload behaves.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

TEMPLATE = "templates/agent/README.md"
SKILL = "skills/istio-mesh/SKILL.md"
GITOPS = "examples/gitops/README.md"

# Document -> successive (first line, line after the end) prefixes that narrow it to the intended section.
SECTIONS = {
    TEMPLATE: (("## What each document does", "## "),),
    SKILL: (("## Steps", "## "), ("2. Require STRICT mutual TLS (MSH-001)", "3. ")),
    GITOPS: (("# Example GitOps path", "| Path |"),),
}
EDITED = (SKILL, GITOPS)

LEAD_IN = "Scope of `uk8s-default` under [MSH-001](../../rules/istio.md#msh-001-strict-mutual-tls)"
COPY_START = "in Istio 1.31.4, sidecar"
COPY_END = "nothing is claimed for ambient mode."

RUNTIME_CAVEAT = (
    "This is source-confirmed selection only: runtime behaviour, actual workload mTLS and work-cluster results are "
    "unverified, and nothing is claimed for ambient mode."
)

# Written here, not read from the template, so that the same wrong edit in all three documents is still rejected.
CLAUSES = {
    "scope-version": ("in Istio 1.31.4, sidecar",),
    "selection-inputs": (
        "uses selector, namespace and creation timestamp, not a required object name",
        "the name is used for logging, not selection",
    ),
    "selector-scope": (
        "An absent or empty selector is evaluated by namespace",
        "Outside the mesh root namespace a selector-less policy is namespace-wide",
        "the root namespace has separate mesh-wide treatment",
    ),
    "oldest-policy": (
        "the oldest by creation timestamp is selected",
        "`uk8s-default` is not guaranteed to be the effective one if an older namespace-wide policy exists",
    ),
    "evidence-labels": ("2026-11-27", "specialist Istio and mesh", "work-unverified"),
    "runtime-caveat": (RUNTIME_CAVEAT,),
}

API_PROTO = "https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto"
APPLIER = "https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go"
SOURCES = {
    "source-api": API_PROTO + "#L135-L141",
    "source-applier": APPLIER + "#L369-L407",
    "source-api-scope": API_PROTO + "#L141-L146",
    "source-applier-timestamp": APPLIER + "#L406-L420",
}

# Openings and endings of the two replaced caveats.
STALE = (
    "Open and unverified",
    "has not been confirmed from the reference text",
    "do not report namespace-wide STRICT from such a manifest alone",
    "in each set applies namespace-wide",
    "template's limits",
    "before any real use",
)


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def collapse(text):
    return " ".join(text.split())


def notes(path, text):
    """The whitespace-collapsed paragraphs of the intended section that start with the lead-in."""
    lines = text.split("\n")
    for first, after in SECTIONS[path]:
        starts = [i for i, line in enumerate(lines) if line.startswith(first)]
        if len(starts) != 1:
            return []
        start = starts[0]
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith(after)), None)
        if end is None:
            return []
        lines = lines[start:end]
    paragraphs = (collapse(p) for p in re.split(r"\n[ \t]*\n", "\n".join(lines)))
    return [p for p in paragraphs if p.startswith(LEAD_IN)]


def canonical_copy(template_text):
    """The shared wording, sliced from the template's note. Raises rather than return a partial reference."""
    found = notes(TEMPLATE, template_text)
    if len(found) != 1:
        raise AssertionError(f"{TEMPLATE}: expected one scope note, found {len(found)}")
    note = found[0]
    start = note.find(COPY_START)
    end = note.find(COPY_END, start)
    if start < 0 or end < 0:
        raise AssertionError(f"{TEMPLATE}: copy boundary missing from the scope note")
    return note[start:end + len(COPY_END)]


def check_note(path, text, copy):
    """(path, finding ID) for each problem with the document's scope note; empty means accepted."""
    found = notes(path, text)
    if len(found) != 1:
        return [(path, "note-count")]
    note = found[0]
    findings = [(path, name) for name, clauses in CLAUSES.items() if any(c not in note for c in clauses)]
    findings += [(path, name) for name, url in SOURCES.items() if f"]({url})" not in note]
    expected = f"{LEAD_IN}: {copy}"
    # The template may carry its own checker sentence after the shared wording; the other two may not.
    agrees = note.startswith(expected) if path == TEMPLATE else note == expected
    if not agrees:
        findings.append((path, "copy"))
    return findings


def newest_for_oldest(text):
    return text.replace("oldest", "newest")


def without_link(text):
    # The whitespace after the link goes too: a link alone on its line would leave a blank line and split the note.
    link = r"\[[^\]]*\]\(" + re.escape(SOURCES["source-applier-timestamp"]) + r"\)\s*"
    return re.sub(link, "", text)


def observed_claim(text):
    caveat = r"\s+".join(re.escape(word) for word in RUNTIME_CAVEAT.split())
    return re.sub(caveat, "Workload mTLS was observed on a running cluster.", text)


# (mutation, the finding it must produce)
MUTATIONS = (
    (newest_for_oldest, "oldest-policy"),
    (without_link, "source-applier-timestamp"),
    (observed_claim, "runtime-caveat"),
)


class PeerAuthenticationDocsTest(unittest.TestCase):
    def setUp(self):
        self.copy = canonical_copy(read(TEMPLATE))

    def test_scope_notes_agree_and_carry_clauses_and_sources(self):
        for path in SECTIONS:
            with self.subTest(document=path):
                self.assertEqual([], check_note(path, read(path), self.copy))

    def test_scope_stale_caveats_are_gone(self):
        for path in EDITED:
            text = collapse(read(path))
            for fragment in STALE:
                with self.subTest(document=path, fragment=fragment):
                    self.assertFalse(fragment in text, f"{path}: stale caveat text {fragment!r}")

    def test_mutated_notes_are_rejected(self):
        for path in SECTIONS:
            for mutate, finding in MUTATIONS:
                with self.subTest(document=path, finding=finding):
                    text = read(path)
                    self.assertEqual([], check_note(path, text, self.copy))
                    mutated = mutate(text)
                    before, after = notes(path, text), notes(path, mutated)
                    self.assertEqual(1, len(after), f"{path}: mutation lost the note")
                    self.assertNotEqual(before, after, f"{path}: mutation did not change the note")
                    # Only the intended finding, plus the copy mismatch: a mutation must not damage the rest of the note.
                    self.assertEqual({(path, finding), (path, "copy")}, set(check_note(path, mutated, self.copy)))


# Independent expected values for the three bullets in the factory limits section.
FACTORY_EXPECTED = (
    "**Checker only.** The manifest check treats a PeerAuthentication as namespace-wide only if it is in the set's namespace and has no `spec.selector` key. Even an empty selector key excludes it from that classification. The check does not inspect the policy's object name.",
    "**Istio sidecar selection (source-confirmed).** Istio 1.31.4 treats policies with absent or empty selectors as namespace-wide outside the mesh root namespace, where they receive separate mesh-wide treatment. Among applicable namespace-wide policies, the oldest by creation timestamp is selected regardless of object name. Sources: [PeerAuthentication API](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L135-L146) and [sidecar policy applier](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L369-L420), checked 2026-11-27; specialist: Istio and mesh.",
    "**Evidence limits.** Effective policy and actual workload mTLS are `unverified-runtime`: a checker pass is not runtime evidence. The work cluster is `work-unverified`. Nothing here establishes ambient behaviour.",
)
FACTORY_CLAUSES = {
    "checker-selector": (0, "has no `spec.selector` key. Even an empty selector key excludes it"),
    "sidecar-selector": (1, "policies with absent or empty selectors as namespace-wide"),
    "sidecar-root": (1, "outside the mesh root namespace, where they receive separate mesh-wide treatment"),
    "sidecar-precedence": (1, "the oldest by creation timestamp is selected"),
    "api-citation": (1, "[PeerAuthentication API](https://github.com/istio/api/blob/1.31.4/security/v1beta1/peer_authentication.proto#L135-L146)"),
    "applier-citation": (1, "[sidecar policy applier](https://github.com/istio/istio/blob/1.31.4/pilot/pkg/security/authn/policy_applier.go#L369-L420)"),
    "runtime-evidence": (2, "actual workload mTLS are `unverified-runtime`: a checker pass is not runtime evidence"),
    "work-cluster-evidence": (2, "The work cluster is `work-unverified`."),
}


def factory_bullets(text):
    """Parse complete bullets in the named section before finding normalized boundaries."""
    lines = text.splitlines()
    heading = "### Known limits of the manifest check"
    starts = [i for i, line in enumerate(lines) if line == heading]
    if len(starts) != 1:
        raise AssertionError("factory heading count")
    section = []
    for line in lines[starts[0] + 1:]:
        if line.startswith("### ") or line.startswith("## "):
            break
        section.append(line)
    bullets = []
    for line in section:
        if line.startswith("- "):
            bullets.append(line[2:])
        elif line.strip() and bullets:
            bullets[-1] += " " + line.strip()
    bullets = [collapse(bullet) for bullet in bullets]
    before = [i for i, bullet in enumerate(bullets) if bullet.startswith("SandboxTemplate ")]
    after = [i for i, bullet in enumerate(bullets) if bullet.startswith("Negative matches ")]
    if len(before) != 1 or len(after) != 1 or after[0] != before[0] + 4:
        raise AssertionError("factory note boundaries")
    values = bullets[before[0] + 1:after[0]]
    labels = ("**Checker only.**", "**Istio sidecar selection (source-confirmed).**", "**Evidence limits.**")
    if any(not value.startswith(label) for value, label in zip(values, labels)):
        raise AssertionError("factory note labels")
    return values


def validate_factory_bullets(values):
    findings = []
    if "other than `default`" in values[0]:
        findings.append("stale-caveat")
    for name, (index, clause) in FACTORY_CLAUSES.items():
        if clause not in values[index]:
            findings.append(name)
    if tuple(values) != FACTORY_EXPECTED:
        findings.append("wording")
    return findings


class FactoryCheckerLimitsTest(unittest.TestCase):
    def test_factory_checker_limits(self):
        values = factory_bullets(read("docs/FACTORY.md"))
        self.assertEqual([], validate_factory_bullets(values))
        self.assertEqual(FACTORY_EXPECTED, tuple(values))

    def test_factory_checker_mutations(self):
        real = read("docs/FACTORY.md")
        rewrapped = real.replace("**Checker only.**", "**Checker\n  only.**", 1).replace(
            "- Negative matches", "- Negative\n  matches", 1)
        self.assertIn("**Checker\n  only.**", rewrapped)
        self.assertIn("- Negative\n  matches", rewrapped)
        parsed = (factory_bullets(real), factory_bullets(rewrapped))
        self.assertEqual(parsed[0], parsed[1])
        mutations = (
            (0, "The check does not inspect the policy's object name.", "A policy named other than `default` is unverified.", "stale-caveat"),
            (0, "has no `spec.selector` key. Even an empty selector key excludes it", "has no `spec.selector` key or an empty key. An empty selector key includes it", "checker-selector"),
            (1, "policies with absent or empty selectors as namespace-wide", "policies with absent selectors as namespace-wide, rejecting empty selectors", "sidecar-selector"),
            (1, "outside the mesh root namespace, where they receive separate mesh-wide treatment", "including the mesh root namespace", "sidecar-root"),
            (1, "the oldest by creation timestamp is selected", "the newest by creation timestamp is selected", "sidecar-precedence"),
            (1, FACTORY_CLAUSES["api-citation"][1], "PeerAuthentication API", "api-citation"),
            (1, FACTORY_CLAUSES["applier-citation"][1], "sidecar policy applier", "applier-citation"),
            (2, FACTORY_CLAUSES["runtime-evidence"][1], "actual workload mTLS was observed", "runtime-evidence"),
            (2, "The work cluster is `work-unverified`.", "The work cluster is verified.", "work-cluster-evidence"),
        )
        for input_name, values in zip(("real", "rewrapped"), parsed):
            self.assertEqual([], validate_factory_bullets(values))
            for index, old, new, diagnostic in mutations:
                with self.subTest(input=input_name, diagnostic=diagnostic):
                    changed = values.copy()
                    changed[index] = changed[index].replace(old, new, 1)
                    self.assertNotEqual(values[index], changed[index])
                    for other in set(range(3)) - {index}:
                        self.assertEqual(values[other], changed[other])
                    self.assertIn(diagnostic, validate_factory_bullets(changed))


if __name__ == "__main__":
    unittest.main()
