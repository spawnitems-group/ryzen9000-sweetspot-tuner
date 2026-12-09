# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

> Status: application in preparation. Until a release says "signed" in its release notes, the binaries are **unsigned**;
> verify them with the SHA256 checksums and the VirusTotal link of each release.

## What is signed
Only binaries built from this repository by the GitLab CI pipeline (`.gitlab-ci.yml`, job `windows-build`):
`Ryzen9000_SweetSpot_Tuner.exe`, `zen5_smu_bridge.exe` and `zen5_stress.exe`.
Third-party tools (PawnIO, RyzenSMU module, Prime95, y-cruncher) are **not** part of the release. The app downloads them
only on request, from their official sources, over HTTPS with certificate verification.

## Team roles
| Role | Who |
|---|---|
| Author / committer | [SpawnItems](https://gitlab.com/spawnitems-group) (project owner) |
| Reviewer | Project owner - every change from outside contributors is reviewed before merge |
| Approver | Project owner - every signing request is approved by hand |

All team members use multi-factor authentication for GitLab and SignPath.

## Privacy policy
This program will not transfer any information to other networked systems unless specifically requested by the user
or the person installing or operating it. See [PRIVACY.md](PRIVACY.md).

## System changes and uninstall
The tuner changes Curve Optimizer and PBO limits **only in the CPU's volatile SMU memory** - a reboot always returns to
the BIOS values. Windows Task Scheduler entries are created only for two purposes: applying the validated daily values at logon
(after a completed run) and continuing an interrupted run after a freeze (removed again when the run ends or the user
cancels). **Back to factory** in the app resets the CPU to factory values and removes the logon task; deleting the folder
removes the program completely (portable, no installer, no registry entries).
