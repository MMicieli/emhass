# Fork PR SonarQube analysis — #1401 prototype

Status: research only, not enabled. Based on upstream `c884b7a9d94dff8c14e3e5f4b27df112f124e593`.
The existing `CodeCov` workflow and `docs/develop.md` remain authoritative. Do not enable a
privileged scanner on the strength of the offline policy tests.

## Requirements

Retain the Option 2 agreement in #1401/#1413: CI-based Sonar analysis, existing Codecov coverage,
quality-gate enforcement and no secret exposure to untrusted execution. Do not make a check
mandatory before all eligible contribution paths can produce it consistently. No application,
configuration, optimizer, solver, deployment or user-facing API changes are in scope.

Target behaviour, subject to proof of feasibility and maintainer agreement:

| Event | Action |
| --- | --- |
| Draft PR opened/updated | No automatic authenticated scan |
| Non-draft PR opened/reopened/updated or marked ready | Analyse current revision unless equivalent analysis is completed or running |
| Author or maintainer posts exact `/sonar review` on an open PR | Request analysis (including drafts); coalesce equivalent running request |
| Maintainer manual dispatch | Same on-demand behaviour, no contributor access to dispatch |
| Unauthorised or malformed request | Ignore |
| PR closed | Cancel unnecessary work; never publish a new current verdict |
| Base or relevant analysis configuration changes | Invalidate prior result and analyse new revision as appropriate |

A gate failure is a completed verdict. A cancelled, expired, mismatched, or unavailable result is
not a reusable verdict. Identity covers repository, PR number, full head/base SHAs and a fingerprint
of the actual trusted analysis settings, scanner, coverage contract and gate policy. A timestamp or
head-SHA-only record is insufficient. If the effective gate policy cannot be fingerprinted reliably,
fail closed on reuse rather than pretending the settings are unchanged.

## Offline policy proof of concept

`.github/scripts/sonar_review_policy.py` is pure decision logic. It does not receive GitHub events,
verify actor identity, store records, cancel runs, schedule scans, validate coverage, handle secrets,
or publish checks. Those are integration responsibilities. The policy accepts only facts already
verified by the trusted controller. `tests/test_sonar_review_policy.py` exercises trigger, duplicate,
revision and publication decisions. Run:

```sh
uv run --no-sync pytest tests/test_sonar_review_policy.py
uvx ruff check .github/scripts/sonar_review_policy.py tests/test_sonar_review_policy.py
uvx ruff format --check .github/scripts/sonar_review_policy.py tests/test_sonar_review_policy.py
```

## Integration design to qualify (not implemented)

1. Preserve ordinary `pull_request` coverage generation as a secret-free path for forks. Investigate
   trusted event routing on the default branch, including how to request/reuse coverage for a draft.
   A comment handler may inspect metadata or request an existing unprivileged run; it must not run
   contributor-controlled code, shell commands, or workflow files. Do not grant a write token to the
   test job. Check current GitHub public-repository event restrictions before selecting a trigger.
2. Bind runs to GitHub API facts: verify repository, original PR, event, run and attempt, head and base
   SHAs, workflow identity, approval, draft state and actor association/permissions. Obtain the actor
   and PR metadata from the API, not from the comment text or artifacts. Reject ambiguous associations.
   Serialize by repository/PR and recheck identity before scheduling and reporting. A concurrent newer
   revision must not be blocked by or inherit an older run. Test cancellation and race handling.
3. Evaluate a separate scanner job using a fresh hosted runner, trusted workflow and pinned actions,
   minimal permissions, a project-scoped analysis credential, no persistent checkout credentials or
   untrusted caches, and only trusted scanner parameters. Never install PR dependencies or execute
   PR code in that environment. Treat source trees, XML, archive paths, symlinks, configuration and
   file contents as untrusted inputs; qualify an allowlisted, bounded, non-executing transfer and
   reject unsupported input. Keep scanner output and records bound to the original PR.
4. Distinguish identity, integrity and validity. A coverage artifact from a fork can be fabricated even
   when the GitHub run/commit identity and XML format are correct. Do not describe it as trustworthy
   or use it to enforce a mandatory coverage gate without an explicit coverage trust design and
   maintainer approval. A valid-looking fabricated report is a required negative-control experiment.
   Determine whether Sonar's documented PR source/base checkout and coverage requirements can be met
   together without unsafe execution or misleading decoration.
5. Qualify reporting for passed, failed, unavailable and cancelled results. Store controller-owned
   records, never trust comments or coverage artifacts as verdicts. Verify actual Sonar analysis ID,
   original PR identity and exact revision. Recheck the PR and effective policy after analysis, and
   prevent stale checks from being interpreted as current. Check for external Sonar settings changes.
6. Demonstrate integration on an isolated test project with synthetic credentials before asking David
   to approve a narrow authenticated upstream test. Do not create temporary branches in upstream,
   use production credentials, trigger publishing workflows or change branch protection in the PoC.

References:
- [GitHub: securely using pull_request_target](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target)
- [GitHub: secure use reference](https://docs.github.com/en/actions/reference/security/secure-use)
- [GitHub: workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
- [SonarQube Cloud: analysis parameters](https://docs.sonarsource.com/sonarqube-cloud/analyzing-source-code/analysis-parameters/parameters-not-settable-in-ui)
- [SonarQube Cloud: coverage](https://docs.sonarsource.com/sonarqube-cloud/analyzing-source-code/test-coverage/overview)

## Release and documentation gates

- [x] Offline policy contract: draft/ready, authorised comment, automatic event, identity, running and terminal deduplication, stale publication.
- [ ] Real event fixtures and permission/authorisation verification, including forks and Dependabot.
- [ ] Safe coverage handoff; malicious valid-looking coverage negative control; no credential access.
- [ ] Scanner isolation and safe source/config ingestion, with adversarial validation.
- [ ] Direct Sonar decoration for the actual PR and revision; real quality-gate pass/fail/unavailable.
- [ ] Concurrency, stale base/head, cancellation, retry and rate/cost limits.
- [ ] Existing internal/master analysis, coverage upload, and quality gate unchanged.
- [ ] Full upstream CI, Ruff, targeted mutation checks, docs build and rendered link check.
- [ ] Maintainer agreement and authenticated upstream validation before enablement.

Once operational, update `docs/develop.md` (canonical human guidance): trigger matrix, command,
permissions, draft deduplication, actual status meanings, reruns, stale results, coverage/credential
limitations, troubleshooting and maintainer fallback. Keep the temporary verification instructions
until an approved replacement exists; clearly mark any retained legacy procedure. Check
`CONTRIBUTING.md`, `AGENTS.md`, `docs/develop_ai_coders.md`, PR templates, workflow descriptions,
README, all docs/cookbooks/study cases, and generated LLM references for affected references; link
to the canonical guide rather than duplicate it. A CI-only change must not create unrelated edits to
installation, API, optimiser, user manuals or automation examples. Rebuild docs and regenerate only
repo-managed outputs using existing tooling. No claim of a working command until integration tests pass.

The prototype does not change existing documentation or workflows because there is no changed live
behaviour yet. This note records the proposed contract and requirements without misleading users.

## Evidence for this milestone

- Python 3.12.16: 12 focused pytest tests and 18 subtests passed; the standard-library test runner also passed all 12.
- Ruff 0.17.7: check and format passed with upstream's Python 3.12/100-column settings.
- Six targeted offline mutations were detected: weakened revision matching, absent comment authorisation, completed-result rerun, automatic draft run, stale publication, and duplicate running request.
- These are offline policy results, not GitHub Actions, SonarQube, security-isolation, full EMHASS suite or Sphinx build results. Full checkout and authenticated test-project access were unavailable in the execution environment.
