"""Fixed documentation additions shared by the scanner and closer."""

SCAFFOLDS = {
    'ENC-001': ('readiness-connections.md', """# Connection inventory

Status **work-unverified**. Network and application owners complete one row per actual connection,
including callbacks and provider hops. Record evidence separately for encryption, peer verification
and rejection of plaintext.

| Caller | Receiver | Transport and termination | Peer verification | Plaintext rejection | Evidence and owner |
| --- | --- | --- | --- | --- | --- |
| TBD | TBD | Unknown | Unknown | Unknown | Pending |
"""),
    'MSH-008': ('readiness-mesh-exceptions.md', """# Mesh participation inventory

Status **work-unverified**. The mesh owner records each workload's participation and documents how
each connection involving a workload outside the mesh is protected. Include the actual runtime
for the selected profile and cite attributable evidence.

| Workload | Participation | Connection protection | Evidence and owner |
| --- | --- | --- | --- |
| TBD | Unknown | Unknown | Pending |
"""),
}
