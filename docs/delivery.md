# Local GitHub delivery

Run from a clean Kurator checkout with Python 3.11+, Git, an authenticated GitHub CLI account with push access, and the local CI prerequisites. The remote must be a single GitHub repository named `origin` with a `main` branch. Review both fetch and push URLs before publishing. Local delivery supports `master` and `main`.

Replace `X.Y.Z` with the committed version. Start on the release commit after updating the version and changelog and removing GitHub Actions workflows.

```sh
git fetch origin main
python scripts/ci.py release --version X.Y.Z
python scripts/deliver.py --version X.Y.Z
```

The third command is a dry run. It reads GitHub and Git refs and prints the target repository, commit, tag and missing uploads. It does not create a tag, push or change a release.

Delivery checks the commit and project version against `.ci/release/X.Y.Z/release.json`. All eleven stages must be present and pass, with one exception for a skipped Docker stage. Both distributions must match the file list, SHA256SUMS, package name and internal version. The release directory must contain exactly the wheel, sdist, SHA256SUMS and release.json. Preserve that directory for retries. This evidence is generated locally and assumes a trusted workstation.

The delivery command also extracts the standalone HTML guide directly from the verified wheel when present. It verifies this extra asset using GitHub's reported SHA-256 digest.

After reviewing the dry run, publish explicitly.

```sh
python scripts/deliver.py --version X.Y.Z --publish
```

The command requires the current remote `main` tip to match the fetched tracking ref and be an ancestor of HEAD. It creates an annotated `vX.Y.Z` tag and atomically pushes the checked commit to `origin/main` with the tag. The push uses no force flags. It then creates a draft GitHub Release, uploads the files and verifies the GitHub asset digests before making the draft public. It does not publish to PyPI or a container registry.

## Recovery

If the push or upload fails, keep the exact commit and release directory. Fetch `origin main` again if needed. Rerun the dry run and then the same delivery command with `--publish`. A matching local annotated tag is reusable. If both remote refs already identify this commit, the push is skipped. Matching release assets are retained. A conflicting tag, divergent branch, unexpected asset or missing or different asset digest stops delivery. Inspect the remote state before deciding how to proceed. Never force-push or replace a published version to recover a retry.
