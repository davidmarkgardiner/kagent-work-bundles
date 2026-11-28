# Public safety rules

## PUB-001: Public-safe repository content

- **MUST:** repository content MUST NOT contain secrets, internal or tenant-specific hostnames, IP addresses outside the documentation ranges, tenant or subscription IDs, or an employer name; environment values appear only as `<UPPER_SNAKE_CASE>` placeholders.
- **Check:** the `public-safety` check in `tools/check_bundle.py`.
- **Status:** upstream-recommended, work-unverified
- **Source:** Kubernetes "Good practices for Kubernetes Secrets", https://kubernetes.io/docs/concepts/security/secrets-good-practices/, Kubernetes v1.37 documentation (the current docs version, matching the v1.37 pins in `versions.lock.json`), checked 2026-11-26 ("Avoid sharing Secret manifests": checking a Secret manifest in to a source repository makes the secret "available to everyone who can read the manifest").
- **Specialist:** Kubernetes security and encryption
