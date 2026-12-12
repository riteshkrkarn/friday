# Repository detachment and licensing preparation

This document records a preliminary technical inventory, not a legal opinion or a certification of license compliance. Review the exact contents of each release and obtain legal advice where appropriate.

## Repository eligibility

On 13 December 2026, the public GitHub repository metadata for `riteshkrkarn/Friday` reported that it was public, was a fork of `open-jarvis/OpenJarvis`, had zero child forks, and had a size value of 85,501 KB. These observations indicate that it appears to meet GitHub's documented self-service requirements of a public fork, under 1 GB, with no child forks. Eligibility and administrative access must be checked again on GitHub immediately before any action.

GitHub describes [leaving a fork network](https://docs.github.com/en/pull-requests/how-tos/work-with-forks/detaching-a-fork) as permanent and warns that issues, pull requests, stars, watchers, comments, child forks, wikis and other metadata are not retained. Commit metadata is retained. Confirm the current behavior and export anything needed before proceeding.

At the time of inspection, `main` was the only published branch. Several other branches exist locally in other worktrees. A local branch listing is not a backup of the repository's issues, settings, releases, or other GitHub metadata.

## Upstream and attribution

- The root [LICENSE](../../LICENSE) is Apache License 2.0 and contains the OpenJarvis copyright notice. The [README](../../README.md) and [NOTICE](../../NOTICE) identify OpenJarvis as the base.
- The inspected OpenJarvis `main` was `a626c1b359cbcd989328f96556e0b53f86bd7ae2`. The Git merge base with Friday was `c05ebe99e524a269a08d017ce3730a436ab4c46b`. A merge base identifies shared history for comparison, not a legal determination of authorship or the scope of the upstream license.
- The tracked files in both the current Friday checkout and inspected upstream tree contained a root `LICENSE` and no file named `NOTICE`. The repository search did not establish whether individual assets or bundled dependencies carry separate notices.
- [Modified upstream file candidates](modified-upstream-files.txt) lists paths present in the merge base and modified in Friday at `79a7bfb2b070c3f3bbd3daa5dcb2e55da4a8664a`. It is an inventory for review. It does not itself establish compliance with the Apache license's requirement for notices on modified files. It excludes new, deleted and renamed paths, and cannot resolve the origin of imported code or assets.
- In the standalone migration, modification comments were added to 127 comment-compatible files in that inventory. The 14 structured, generated or binary paths listed in [non-commentable modified files](non-commentable-modified-files.txt), along with renames and imported materials, still require format-specific attribution and license review.

## Items requiring review

1. **Modified files.** Apache 2.0 section 4(b) calls for prominent notices on modified files. Compare Friday with the appropriate upstream sources, review the candidate inventory and add or verify suitable file-level notices. Review file formats that cannot carry comments, generated files, renames and files subsequently imported or modified. Git history and the manifest are useful evidence but should not be assumed to replace file-level notices.
2. **Desktop license metadata.** The Python package declares Apache 2.0, while `frontend/src-tauri/Cargo.toml` declares MIT. The same MIT declaration exists in the inspected OpenJarvis upstream. Confirm the intended license and whether there are separate applicable terms before changing this metadata or presenting the desktop package as exclusively Apache-licensed.
3. **Assets and dependencies.** Inventory the licenses and attribution requirements for shipped code, fonts, icons, logos, media, and transitive dependencies in each source or binary distribution. The retained OpenJarvis-branded assets and demo reel need particular review for copyright, trademark and branding permissions. A dependency manifest alone is not proof of a package's redistribution rights.
4. **Distribution contents.** Confirm that source archives, Python wheels, desktop installers and any future binary releases include the applicable license and notices. Check each artifact independently. Do not remove existing upstream copyright or attribution notices.
5. **Name and branding.** Review the rights to the Friday name and logos in the intended markets and avoid implying endorsement by OpenJarvis. This inventory does not include a trademark clearance search.

The [Apache 2.0 license](https://apache.org/licenses/LICENSE-2.0.html) is the primary source for its redistribution and trademark conditions. The [Apache licensing guide](https://infra.apache.org/licensing-howto.html) explains that notice and license contents depend on what is actually included in a distribution.

## Before any repository change

- Confirm the desired repository name and URL, and verify administrative access and current eligibility.
- Inventory and preserve all necessary Git refs, local branches in worktrees, releases, issues, pull requests, discussions, wiki pages, settings, secrets, integrations and workflows. A mirror of Git refs does not preserve GitHub metadata or secrets.
- Create a separate backup and verify that it can be restored. Check the remote default branch and commit IDs against the local repository.
- Complete the applicable license and asset review, including modified-file notices, and verify release artifacts.
- Review the current GitHub warnings and expected effects before leaving the network or deleting anything. If the self-service option is unavailable, consider GitHub Support or a separately verified new repository before deleting the existing one.
