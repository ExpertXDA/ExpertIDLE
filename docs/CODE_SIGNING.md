# Code signing policy

The ExpertIDLE Windows release workflow is prepared for the SignPath Foundation open-source program. Signing requires an approved SignPath project and a Windows build with verifiable GitHub Actions provenance. Published releases that predate signing may contain unsigned installers.

When signing is active, SignPath.io will provide the signing service and SignPath Foundation will be the publisher shown in the installers' certificate. ExpertX_DA is the developer of ExpertIDLE.

| Responsibility | Maintainer |
| --- | --- |
| Committer and reviewer | [ExpertX_DA](https://github.com/ExpertXDA) |
| Release signing approver | [ExpertX_DA](https://github.com/ExpertXDA) |

Maintainers must enable multi-factor authentication for GitHub and SignPath before signing releases. Changes proposed by outside contributors require review. The signing approver checks the release commit and artifacts before approving the SignPath request. [Privacy policy](PRIVACY.md)

## Configure SignPath

1. In the approved SignPath project, link the GitHub.com trusted build system to `ExpertXDA/ExpertIDLE`. Grant the SignPath GitHub App access to this repository if required by the project's origin policy.
2. Create the `windows-installers` artifact configuration from [the XML in this repository](../.github/signpath/windows-installers.xml). It identifies the two Windows x64 Setup EXEs and requires both to declare the release's ExpertIDLE product version.
3. Use a release signing policy with origin verification, the `main` branch, GitHub-hosted runners, and manual approval. Give the CI API token submission access to this project and policy.
4. Configure the repository secret `SIGNPATH_API_TOKEN` and the repository variables `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG`, and `SIGNPATH_SIGNING_POLICY_SLUG` with the values from SignPath.

## Publish a signed release

1. Commit the release version and its changelog entry to `main`. Follow the [first-run checklist](FIRST_RUN.md).
2. Open **Actions → Windows release → Run workflow** and enable `publish`. The workflow builds the Offline and Online installers from the selected commit on a GitHub-hosted Windows runner and sends them in one signing request. Run with `publish` disabled to verify packaging independently.
3. Review the SignPath request and approve it while the workflow is running. The signing step waits up to five and a half hours for approval.
4. The publication job requires valid timestamped Authenticode signatures from SignPath Foundation on both EXEs. It hashes the signed files, uploads the archives and installers to a draft, and publishes after the upload succeeds. An existing release for the version stops the workflow.

[SignPath Foundation terms](https://signpath.org/terms) · [SignPath GitHub integration](https://docs.signpath.io/trusted-build-systems/github)
