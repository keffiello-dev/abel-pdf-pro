# Code signing policy

## Status

SignPath Foundation application in preparation. Current CI downloads are **unsigned**. No SignPath sponsorship or certificate has been granted yet.

## Responsibilities

- Author, reviewer and release approver: [keffiello-dev](https://github.com/keffiello-dev) (Abel Tjoelker).
- The maintainer reviews every change and manually approves each signing request.
- Contributors submit pull requests; the maintainer reviews them before merging.
- All maintainers must use multi-factor authentication on GitHub and SignPath. Completion of account MFA setup must be verified before signing is enabled.

## Release controls

Only ABEL PDF Pro executables built by the Windows build workflow from this repository's reviewed source commit may be submitted. Each artifact includes its source commit and SHA-256 manifest. Product name and version are embedded in the executable. Dependencies retain their original upstream identity and licenses; they are not submitted as our own code for signing.

Pull requests build without signing credentials. CI has read-only repository permissions. Builds do not publish releases or sign automatically. A successful build alone is not release approval. Signing remains disabled until SignPath accepts the project and its artifact configuration and manual approval controls are configured.

If accepted and active, add the required attribution to the homepage and release pages: “Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org)”. Until then this is a proposed policy, not a claim of support.

See [privacy policy](PRIVACY.md) and [SignPath conditions](https://signpath.org/terms.html).
