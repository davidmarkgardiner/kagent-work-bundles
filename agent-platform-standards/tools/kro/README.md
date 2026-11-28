# Offline kro renderer

`render.py` validates a SecureAgent owner request against one of the bundle's RGDs and expands it to the resources kro
would create, offline: Python 3.11 or later, standard library only, no cluster, no network. The rules are in
[rules/kro.md](../../rules/kro.md) and the design in [docs/KRO.md](../../docs/KRO.md).

```bash
python3 tools/kro/render.py rgd/uk8s-secure-agent.yaml examples/gitops/secure-agents/hello.yaml           # print YAML
python3 tools/kro/render.py rgd/uk8s-secure-agent-09.yaml examples/kro/classic/hello.yaml --out <DIR>      # write <DIR>/<name>.yaml
```

| Exit code | Meaning |
| --- | --- |
| 0 | Rendered |
| 1 | The owner request is rejected; one `rejected: <path>: <reason>` line per problem on stderr |
| 2 | Usage error, unreadable file, unsupported YAML, or an RGD outside the supported subset |

From Python: `render.render(rgd, instance)` returns the resources, raises `render.Rejected` (with `.problems`) for a bad
request and `render.RenderError` or `cel.CelError` for an RGD it cannot render faithfully. The `kro` check in
`tools/check_bundle.py` and the agent map use the same functions.

## What it reimplements, and from where

Each item follows the kro v0.10.0 documentation at tag `v0.10.0` (commit `3bc58f0e76d9`, checked 2026-11-27), and
`tests/test_kro.py` encodes the documented examples.

| kro behaviour | Source | Here |
| --- | --- | --- |
| The schema becomes the instance CRD; Kubernetes rejects invalid instances before kro runs | [`concepts/rgd/02-schema.md`](https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/rgd/02-schema.md) | `validate()` |
| SimpleSchema types and the markers `required`, `default`, `enum`, `pattern`, `minLength`, `maxLength`, `minItems`, `maxItems`, `minimum`, `maximum`, `listType`, `listMapKey`, `description`, `immutable` | [`api/specifications/simple-schema.md`](https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/api/specifications/simple-schema.md) | `Field` |
| `metadata.validation.name` constrains instance names | `02-schema.md`, "Validating Instance Names" | `compile_schema()` |
| Unknown fields fail (`kubectl` strict field validation) | [Kubernetes field validation](https://kubernetes.io/docs/reference/using-api/api-concepts/#field-validation) | `check_object()` |
| A whole-value `${...}` keeps its type; several in one string must each be a string | `simple-schema.md`, "Single vs Multi-Expression Fields" | `substitute()` |
| `forEach` is a cartesian product, outer loop first; an empty list creates nothing | [`concepts/reconciliation/03-collections.md`](https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/reconciliation/03-collections.md) | `render()` |
| `includeWhen` skips a resource | [`01-conditional-creation.md`](https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/reconciliation/01-conditional-creation.md) | `render()` |
| `readyWhen` reads only the resource itself, or `each` in a collection | [`02-readiness.md`](https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/reconciliation/02-readiness.md) | `check_graph()` (parsed, never evaluated) |
| CEL: literals, field and index access, `! - * + == != < <= > >= in && \|\| ?:`, `has`, `map`, `filter`, `all`, `exists`, `size`, `string`, `join`, `startsWith`, `endsWith`, `contains`, `json.marshal` | [CEL language definition](https://github.com/google/cel-spec/blob/v0.24.0/doc/langdef.md), [`02-cel-libraries.md`](https://github.com/kubernetes-sigs/kro/blob/v0.10.0/website/docs/docs/concepts/expressions/02-cel-libraries.md) | `cel.py` |

## Where it is stricter than kro, and what it does not do

- A resource may only read resources defined above it. kro orders by dependency; this keeps the renderer simple.
- Any other CEL function, macro or marker is an error (KRO-008), never a guess. `uniqueItems` is refused because
  Kubernetes does not allow it in a CRD schema; use `listType=set`.
- `json.marshal` writes compact JSON with sorted keys and does not apply Go's HTML escaping of `<`, `>` and `&`;
  the owner patterns keep those characters out of every marshalled value.
- Nothing about the live cluster is evaluated: status, `readyWhen`, defaulting by admission webhooks, CEL rules of
  the generated child CRDs, and kro's own type checking of templates against the child schemas. A clean render is not
  a runtime result.
