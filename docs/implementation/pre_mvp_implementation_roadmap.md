# LY Workday — Pre-MVP Implementation Roadmap

## Document status

**Status:** APPROVED / ACTIVE IMPLEMENTATION BASELINE  
**Version:** 1.0  
**Created:** 2026-08-20  
**Dependency review:** completed 2026-08-20  
**Founder approval:** 2026-08-20  
**Planned implementation start:** Saturday, 2026-08-22  
**Owner and product authority:** Founder, Love Yourself  
**Implementation model:** founder-directed, AI-assisted solo development  
**Target:** a verified LY Workday external-beta release and a controlled path
to the first company production deployment

This roadmap converts the approved audit baseline into an executable,
dependency-based implementation program. It is not a second audit, a Jira
backlog, a calendar promise, or permission to implement every idea mentioned in
historical product material.

Canonical input:

* `docs/audit/pre_mvp_code_audit_findings.md`, version 1.0, closed 2026-08-20;
* audit commit `c2a380a70be2f74cb5cbfe8a59ef61de76561d76`;
* 19 accepted Founder Decisions;
* 216 unique numbered findings across 19 finding areas;
* `docs/audit/product_contract.md` and
  `docs/audit/delivery_contract.md`, subject to the authority order recorded in
  the audit.

The roadmap may group and sequence findings. It may not weaken an accepted
product boundary or mark a finding resolved without proportionate code,
migration, test, and operational evidence.

---

## 1. Program objective

Move the repository from the closed pre-MVP audit baseline to one coherent,
beta-ready system:

```text
approved audit
→ reproducible development and infrastructure baseline
→ authoritative data and migration model
→ target lifecycle and removal of rejected legacy behavior
→ canonical content, presentation, and scheduled delivery
→ deterministic access, onboarding, controls, and the AI assistant
→ truthful telemetry, privacy, and reporting
→ hardening and full-system verification
→ isolated testnet acceptance
→ controlled production release
```

The dominant implementation strategy is **remove, consolidate, migrate, and
verify**. It is not feature accumulation on top of the current hybrid system.

### Success condition

The program is complete only when:

1. every audit finding has an explicit disposition and implementation owner;
2. every beta-blocking finding is either `VERIFIED` or covered by an explicitly
   accepted release exception;
3. the database can be recreated and migrated from one authoritative ledger;
4. the target user journeys pass automated and real-device verification;
5. testnet and production are isolated and reproducible;
6. backup, restore, rollback, monitoring, and incident controls are exercised;
7. a completed release checklist records a founder Go/No-Go decision;
8. product hypotheses remain labeled as hypotheses and are measurable without
   misleading denominators or employer-facing individual data.

---

## 2. Working model for a founder + AI team

### 2.1 Deliberately lightweight governance

The project will not use Jira, story points, sprint ceremonies, or a separate
ADR system during MVP implementation.

The operating records are:

| Record | Purpose |
|---|---|
| This roadmap | Program sequence, dependencies, block status, and audit coverage |
| One current work-package plan | Exact scope, files, migrations, tests, and acceptance criteria for the next bounded implementation round |
| Git commits | Authentic implementation history |
| Automated and manual test evidence | Proof that implemented behavior works |
| Private founder daily log in the separate `logs` repository | Optional continuity notes, completed work, blockers, and next package; not PR evidence or a merge prerequisite |
| Release checklist | Final methodical Go/No-Go record |

Important technical decisions use four fields: `context`, `decision`, `reason`,
and `consequence`. If a decision affects implementation or acceptance, its
sanitized record belongs in the work-package document and PR so reviewers can
inspect it. The private founder log may mirror the decision but is not an
application-repository artifact. A separate ADR is created only if the founder
later explicitly asks for one.

### 2.2 Work-package rule

Only the **next** package is expanded into a detailed execution plan. Later
packages stay at roadmap level until their dependencies and current code are
stable. This prevents speculative file/function plans from becoming stale.

Each execution plan must contain:

* objective and non-goals;
* audit IDs and Founder Decisions covered;
* exact files and data stores in scope;
* preconditions and dependencies;
* reversible implementation steps;
* migration/backfill/compatibility treatment;
* test matrix;
* acceptance and rollback criteria;
* documentation updates;
* review instructions.

### 2.2.1 Customer-facing UI and transition completeness

**Founder clarification — 2026-10-17:** every interface encountered by an
employee, test participant, buyer, HR contact or company champion needs an
explicit implementation owner and finished presentation/interaction acceptance.
This applies across the whole journey, including transitions between email,
browser and Telegram. A working backend or an unstyled technical form does not
by itself complete the customer-facing experience.

At execution-plan time, each owning WP inventories its relevant screens,
messages, buttons, links, forms and manual-facing materials. For each touchpoint,
record the audience, entry point, meaningful states, next action/destination,
owning WP and acceptance evidence. Include relevant existing surfaces, not only
new UI. Later WPs remain at roadmap level until their execution planning.

| Touchpoint / journey segment | Presentation and interaction owner |
|---|---|
| Employee enrollment web page, provider choice, email/code flow, handoff confirmation, browser/email/Telegram transitions | WP-04.3; access authority remains WP-04.1 and privacy wording/notice remains WP-04.2 |
| Privacy, support and data-rights instructions, requests and confirmations | WP-04.2; integration with the bot menu in WP-04.3 |
| Telegram onboarding, returning entry, menu, settings and lifecycle controls | WP-04.3 |
| Exercise messages, buttons and terminal feedback states | Existing B3 owners; preserve their contracts and verify consistency in WP-09.4 |
| AI assistant replies, tool-action confirmations and degraded-mode messages | WP-05.1…03 |
| On-demand exercise entry, results and unavailable states | B6 backlog, outside MVP |
| Personal summaries/reports/continuation and permitted company-facing output | WP-07 packages; report-access/privacy authority remains WP-04.2 |
| Existing public website and approved buyer-facing product/contact/next-step presentation | WP-08.3 |
| Company setup instructions, roster submission/validation communication, champion invitation, launch/support/renewal/end-of-access communication | WP-10.1…02; ongoing operational communication in WP-10.4 |

Common acceptance for every applicable touchpoint:

* consistent approved product identity, wording and visual treatment; usable
  layout on supported mobile/desktop surfaces, readable text and controls;
* clear normal, waiting, success, empty/unavailable, invalid, expired/revoked
  and recoverable-error states where applicable; actionable next steps without
  exposing internal IDs, secrets or individual employee behavior;
* buttons and links describe the actual result, offer only configured/available
  actions and preserve context through redirects, app switching, return and
  retry; no dead ends or false success;
* appropriate keyboard/input/focus behavior and disabled/submitting states;
  no duplicate action caused by unclear feedback;
* screenshots or equivalent rendered evidence plus functional journey checks;
  validate actual supported devices during WP-09.4 and company-specific paths
  during WP-10.2.

Each WP finishes the surfaces it owns rather than deferring all presentation to
a final unspecified polish pass. WP-09.4 reconciles the journey inventory across
packages; a critical unowned surface, unfinished technical placeholder or broken
transition blocks release unless covered by an explicit founder exception that
does not weaken privacy/security. This rule does not authorize a new HR portal,
individual employee dashboard, self-service billing, extra sales channel or
other unapproved capability. Existing manual buyer/operator workflows receive
clear materials and feedback without inventing those features.

### 2.3 Review rule

Implementation and review are separate passes even when both use Codex:

1. create a dedicated `wp/<package>-<slug>` branch from the current
   `implementation/pre-mvp` integration branch;
2. implement against an approved work-package contract and run targeted checks;
3. run the package acceptance suite and create a stable diff;
4. perform a fresh-context local review against the diff, audit IDs, and
   acceptance criteria;
5. push only the work-package branch and open a GitHub PR targeting
   `implementation/pre-mvp`;
6. let the configured GitHub code review run; investigate every P0/P1 and every
   behaviorally credible lower-severity finding against the approved target
   architecture;
7. correct valid findings and rerun evidence; document stale-architecture or
   hallucinated findings instead of changing correct target behavior to satisfy
   them;
8. mark the package `VERIFIED` only after local acceptance and the useful
   GitHub review findings are resolved;
9. the founder alone manually merges the PR in GitHub.

The reviewer must inspect behavior, failure paths, migrations, concurrency,
privacy, security, and regressions. It must not merely summarize the author's
changes.

Codex may create commits, push the dedicated work-package branch, open/update
the PR, analyze review comments, and prepare fixes. Codex must not merge a PR,
push package commits directly to `implementation/pre-mvp` or `main`, or bypass
GitHub review. After the founder merges, the local integration branch is updated
from the remote merge result before the next work package starts.

### 2.4 AI workspace and account separation

The current Codex account remains dedicated to Love Yourself because it owns
the local repository and the accumulated audit context. A second separately
managed environment is planned for ATP so the two products do not compete for
one working context.

Saturday's preparation includes:

* establish the second ATP environment/account;
* keep Love Yourself on the current account and workspace;
* choose the least-friction local separation, potentially separate macOS users
  or another native profile arrangement;
* verify repository, shell, Git identity, credentials, and connectors cannot be
  confused across the two products;
* keep product knowledge in repositories and logs, not solely in chat history.

The exact macOS account/profile arrangement is a convenience decision made
during setup. It does not block roadmap approval and does not belong in the
product architecture.

No manual model-routing matrix, token diary, or credit-optimization workflow is
part of this roadmap.

---

## 3. Status and evidence model

### 3.1 Package statuses

| Status | Meaning |
|---|---|
| `NOT STARTED` | Dependencies or approval are not yet satisfied |
| `READY` | Preconditions are met and an execution plan may be written |
| `IN PROGRESS` | The bounded package is being implemented |
| `IMPLEMENTED` | Code/doc/migration changes exist but independent verification is incomplete |
| `IN REVIEW` | Stable diff is under acceptance and regression review |
| `VERIFIED` | Acceptance evidence and review passed |
| `RELEASED` | Verified package is present in the applicable testnet/production release |
| `BLOCKED` | A named external decision, provider, legal, or data condition prevents progress |

Only the founder changes a block to `RELEASED` or accepts a release exception.

### 3.2 Finding lifecycle

```text
AUDITED → PLANNED → IMPLEMENTED → VERIFIED → RELEASED
```

* `IMPLEMENTED` is not synonymous with fixed.
* `VERIFIED` requires evidence proportional to the finding.
* `OK`, resolved, frozen, accepted, deferred, and cross-reference findings are
  still assigned to a package so their invariant or disposition is preserved.
* A deferred finding is verified when the forbidden scope is absent and the
  deferral is correctly documented; it does not require building the deferred
  feature.

### 3.3 Evidence attached to a verified package

Record, where applicable:

* commit SHA and reviewed diff;
* migration version and rehearsal result;
* exact test commands and results;
* seed/reconciliation output;
* built image ID;
* device/Telegram QA record;
* backup and restore evidence;
* release manifest and environment checks;
* unresolved risks or accepted exceptions.

---

## 4. Gates and sequencing rules

### Gate G0 — development may start

Required before the first application-code work package:

* audit and roadmap are committed snapshots;
* every pre-existing dirty-worktree file is classified as keep, discard by
  founder instruction, split into a prior commit, or supersede;
* an implementation branch/baseline is selected deliberately;
* one reproducible local environment and canonical targeted-test command work;
* tracked credentials are rotated and the repository no longer ships `.env`;
* work-package and review conventions are written down.

Railway production does not need to be running merely to write local code.

### Gate G1 — durable-data and production migration may start

Required before company-user enrollment, market launch, or migration of any
non-disposable data:

* Railway daily/weekly backups are enabled;
* a fresh backup is restored to a separate scratch environment;
* the restored physical schema and representative row counts are inspected
  read-only;
* actual data anomalies and legacy rows are recorded;
* one Alembic baseline and forward migration command are established;
* migrations have been rehearsed outside production.

### Gate G2 — feature integration may start

Required before onboarding and the AI assistant are integrated:

* plan-centric lifecycle authority is verified;
* one-current-plan and operation-idempotency boundaries exist;
* canonical content identity and `ExercisePresentation` exist;
* scheduled callback and delivery states are authoritative and race-safe;
* rejected adaptation/engagement paths cannot run.

### Gate G3 — external testnet beta may start

Required before inviting any external beta user:

* production/testnet isolation passes negative tests;
* enrollment/token boundary is implemented;
* privacy notice and rights path are live;
* complete canonical test suite passes;
* real-device user journey passes on iOS and Android;
* monitoring, kill switches, AI assistant limits, backup/restore, and incident runbook
  are exercised;
* no unresolved audit `BLOCKER` applies to testnet beta.

### Gate G4 — first company production deployment may start

Required in addition to G3:

* legal roles, employee notice, contracts, and any DPIA determination are in
  place;
* production roster/identity gateway and revocation are verified;
* company deployment checklist passes;
* capacity test passes at twice the expected peak simultaneous cohort;
* production migration, rollback choice, one-runtime-owner rollout, and smoke
  test are approved;
* no unresolved production `BLOCKER` remains.

### Non-breaking implementation invariant

Every verified package must leave the selected development baseline buildable,
startable, and testable. A future package may complete a feature, but it may not
be required to repair avoidable breakage introduced by an earlier package.

For cross-package database and lifecycle changes:

1. **expand** compatible schema and introduce the target authority;
2. **backfill/reconcile** only facts supported by real data;
3. **switch** all named readers/writers through a tested application boundary;
4. **contract** old columns, enums, tables, routes, jobs, and tests only after a
   final reachability check proves no live consumer remains.

No package may:

* drop a field/state/table while a later package still needs to remove its live
  reader or writer;
* enable an externally reachable partial feature before its persistence,
  authorization, failure, privacy, and test prerequisites pass;
* merge a compatibility shim into a second long-lived source of truth;
* call a future package's unfinished behavior from the active runtime;
* treat a feature flag as a substitute for deleting rejected behavior at the
  owning cleanup gate.

If a target feature spans packages, its new entry surface remains disabled
until the final owning package is `VERIFIED`.

---

## 5. Program dependency map

```text
B0 Readiness
   ↓
B1 Recovery, migration, and data authority
   ↓
B2 Target lifecycle and runtime actions
   ↓
B3 Content, plan generation, presentation, and scheduled delivery
   ↓
B4 Deployment access, privacy minimum, onboarding, and deterministic controls
   ↓
B5 AI assistant integration and bounded agency
   ↓
WP-SCALE-02 Scheduled delivery and participant interaction capacity
   ↓
B7 Telemetry, cycle summary, aggregation, and founder reporting
   ↓
B8 Security hardening, legacy closure, documentation, and tooling cleanup
   ↓
B9 Full-system verification and isolated testnet release
   ↓
B10 Company production gate and controlled launch
```

After WP-05.4 closes B5, the MVP path passes through the mandatory
[WP-SCALE-02 annex](work_packages/WP-SCALE-02_annex.md) before B7.
B6 remains in the backlog.
Event tables are designed under B1, populated by shipped feature paths, and
reconciled and reported under B7.

### Critical package dependency register

This is the execution authority when a block-level arrow is too coarse. A
package does not become `READY` until every listed package/gate is satisfied.

| Package | Required predecessors |
|---|---|
| `WP-00.1` | Approved audit; none inside this roadmap |
| `WP-00.2` | `WP-00.1` repository ownership understood |
| `WP-00.3` | `WP-00.1` baseline selected |
| `WP-00.4` | `WP-00.1`; founder access to relevant credentials/Railway |
| `WP-01.1` | `WP-00.4`; may use only explicitly disposable testnet data until Gate G1 |
| `WP-01.2` | `WP-01.1` physical-schema evidence |
| `WP-01.3` | `WP-01.2` target invariant ledger |
| `WP-01.4` | `WP-01.2`; schema design aligned with `WP-01.3` lifecycle identity |
| `WP-02.1` | `WP-01.3`; reachability/import evidence retained |
| `WP-02.2` | `WP-01.3`, `WP-01.4` |
| `WP-02.3` | `WP-02.2` |
| `WP-03.1` | `WP-01.2`; Delivery UX audit already closed. Package the three founder-approved instructional GIFs (2026-10-01 override); six other exercises need complete text only. DG-08 visual approval is closed. `DG-02` later gates cool-water eligibility only. |
| `WP-03.2` | `WP-03.1`, `WP-01.3` |
| `WP-03.3` | `WP-03.1`, `WP-01.4` |
| `WP-03.4` | `WP-02.2`, `WP-03.3`, `WP-01.4` event operation |
| `WP-03.5` | `WP-02.2`, `WP-02.3`, `WP-03.2`, `WP-03.4` |
| `WP-04.1` | `WP-00.4`, `WP-01.4`, `WP-02.2` |
| `WP-04.2` | `WP-01.4`, `WP-04.1` for deployment-bound notice behavior |
| `WP-04.3` | `WP-03.2`, `WP-03.4`, `WP-04.1`, `WP-04.2`, `DG-01` |
| `WP-05.1` | `WP-02.3`, `WP-03.3`, `WP-04.3` |
| `WP-SCALE-01` annex | Founder-merged `WP-05.1`/`WP-03.5` follow-up; inspect completed-package paths before `WP-05.2` |
| `WP-05.2` | `WP-05.1`, `WP-02.2`, `WP-SCALE-01` annex closure |
| `WP-05.3` | `WP-05.2`, `WP-04.2`, `DG-04` disposition |
| `WP-05.4` | `WP-05.1…05.3` |
| `WP-SCALE-02` annex | Founder-merged `WP-05.4`; verify the scheduled delivery and participant-action paths from `WP-03.4`, `WP-03.5` and `WP-SCALE-01` |
| `WP-06.1` (deferred) | `WP-01.4`, `WP-03.1`, `WP-03.3`, `WP-04.1` |
| `WP-06.2` (deferred) | `WP-06.1`, `WP-03.4`, `WP-04.3`, `WP-05.2` |
| `WP-06.3` (deferred) | `WP-06.2`, `WP-01.4`, `WP-04.2` |
| `WP-07.1` | `WP-SCALE-02` annex closure; authoritative feature paths from `WP-02.2`, `WP-03.4`, `WP-04.3`, `WP-05.3` |
| `WP-07.2` | `WP-07.1` reconciled facts |
| `WP-07.3` | `WP-01.4`, `WP-04.2`, `WP-07.1` |
| `WP-07.4` | `WP-03.5`, `WP-07.1` |
| `WP-08.1` | MVP replacement paths in B2–B5 and B7 that own removed behavior |
| `WP-08.2` | `WP-00.4`, `WP-05.3`, `WP-07.1`; may proceed beside `WP-08.1` |
| `WP-08.3` | `WP-07.4`, `WP-08.1`; core product behavior stable |
| `WP-09.1` | MVP implementation in B1–B5, B7 and B8 complete enough for a release candidate |
| `WP-09.2` | `WP-08.2`; stable runtime responsibilities |
| `WP-09.3` | `WP-01.1`, `WP-00.4`, `WP-08.2`, `WP-09.1` |
| `WP-09.4` | `WP-09.1…09.3`, `DG-03`, required media assets and the repeatable scenarios handed off by `WP-SCALE-02` |
| `WP-10.1` | `WP-04.1`, `WP-04.2`, `WP-07.3`, `WP-09.4`, `DG-06…07` |
| `WP-10.2` | `WP-10.1`, `WP-09.4` verified release candidate |
| `WP-10.3` | `WP-10.2`, `WP-09.3`, Gate G4 |
| `WP-10.4` | `WP-10.3`, `WP-07.2`, `WP-07.3` |

The dependency graph is acyclic. Packages may overlap only where the table
explicitly permits parallel work; a later package never supplies a prerequisite
to an earlier one.

---

## 6. Block 0 — Development and infrastructure readiness

**Status:** `IN PROGRESS`

**Target start:** Saturday, 2026-08-22  
**Objective:** remove setup ambiguity before product refactoring begins.

### WP-00.1 — Freeze the authentic starting baseline

**Status:** `VERIFIED` — local acceptance and GitHub PR review passed;
founder merged PR #248. Evidence in
`docs/implementation/work_packages/WP-00.1_starting_baseline.md`.

**Scope**

* preserve audit commit `c2a380a`;
* inventory the current dirty worktree, including application drafts,
  migrations, tests, documents, virtual environments, R&D copies, caches, and
  OS files;
* determine ownership and disposition for each change without destructive
  cleanup;
* create the implementation branch only after the baseline is understood;
* add ignore rules for local environments, caches, `.DS_Store`, generated
  output, and non-release R&D material as appropriate;
* optionally update the founder's private daily log without making it package
  evidence or a merge prerequisite.

**Exit criteria**

* no unexplained change can leak into the first implementation commit;
* audit artifacts remain recoverable and unchanged;
* `git status` is either clean or every remaining change has a written owner and
  package;
* branch and commit conventions are fixed for the program.

### WP-00.2 — Establish the AI-assisted development workspace

**Status:** `VERIFIED` — workspace separation, founder acceptance, and GitHub
review passed; founder merged PR #249 at `5197284`. Evidence in
`docs/implementation/work_packages/WP-00.2_ai_workspace.md`.

**Scope**

* keep this account/workspace for Love Yourself;
* establish the separate ATP working environment;
* decide whether separate macOS users materially improve native switching;
* verify Git identity, local paths, shells, keys, and connected services are not
  accidentally shared between products;
* add a concise repository `AGENTS.md` only if it provides durable commands and
  safety conventions that would otherwise be repeated in every package;
* adopt one-package/one-execution-context and fresh-context review.

**Exit criteria**

* Love Yourself can be developed without switching into ATP context;
* canonical context is available from repository documents;
* the founder does not need to route tasks manually among models or maintain a
  usage ledger.

### WP-00.3 — Make the local environment reproducible

**Status:** `VERIFIED` — GitHub review completed without findings; founder
merged PR #250 at `d885bb3`. Evidence in
`docs/implementation/work_packages/WP-00.3_reproducible_environment.md`.

**Scope**

* use the supported Python 3.12 patch line locally and pin Python 3.12.14 for
  the release container;
* resolve and lock runtime and test dependencies;
* inspect aiogram 3.5.0 compatibility before choosing an upgrade; upgrade only
  when compatibility or security evidence requires it;
* establish one documented environment bootstrap command;
* establish one canonical targeted-test command and one future full-suite
  command;
* make test imports safe without production secrets or network calls;
* provide local/ephemeral PostgreSQL and Redis for integration tests;
* record the current collection/pass/failure baseline and separate obsolete
  tests from genuine product failures.

**Primary audit coverage:** `OPS-05`, `SEC-08` (dependency reproducibility),
`FSM-07`, `DEL-06`, `RT-15`, `LIF-15`.

**Exit criteria**

* another clean environment can install and collect the intended tests;
* failures are deterministic and classified;
* no production credential is required for collection;
* the environment is ready for package-level red/green development.

### WP-00.4 — Secure configuration and Railway topology

**Scope**

* rotate the tracked Telegram/OpenAI credentials and any related compromised
  secrets;
* untrack `.env`, fix `.gitignore`, and add a restrictive `.dockerignore`;
* define the typed `dev` / `staging` / `prod` configuration contract;
* inventory all required Railway variables without printing secret values;
* choose Docker as the eventual single release artifact and record the current
  `Procfile` conflict for B9;
* define isolated testnet and production services, bots, databases, Redis,
  OpenAI projects, token keys, URLs, alerts, backups, and aggregate sinks;
* define the Railway daily/weekly production-volume backup prerequisite;
* define the scratch restore required by Gate G1;
* record one replica / one polling owner / one scheduler writer as the beta
  topology.

**Primary audit coverage:** `SEC-01…03`, `FD-12`, `FD-18`, `COMP-08`,
`OPS-06…07` (readiness portion).

**Exit criteria**

* no live secret is tracked or copied into the build context;
* invalid production configuration fails closed;
* environment topology and ownership are explicit;
* the production backup/restore gate is explicit, including any accepted
  pre-production exception;
* testnet work cannot write production data.

### Block 0 completion gate

B0 closes when G0 is satisfied. G1 may continue as the first part of B1, but no
production-derived migration is designed from ORM assumptions alone.

---

## 7. Block 1 — Recovery, migration authority, and data foundations

**Status:** `COMPLETE` — every package in the block is `VERIFIED`; the durable
PostgreSQL authorities, migrations, compatibility boundaries, and disposable
database evidence satisfy the documented block objective.
**Depends on:** B0; Gate G1 before any non-disposable or production migration
**Objective:** establish PostgreSQL as reproducible durable truth before the
first large refactor.

### WP-01.1 — Restore, inspect, and establish Alembic authority

**Status:** `VERIFIED` — GitHub review passed; founder merged PR #252 as
`9086951d3005c266b5cd6323b9a8ada2423fec06`, and the automatic Railway rollout
completed successfully with the application, PostgreSQL, and Redis online.

**Deliverables**

* physical schema, enum, constraint, index, row-count, nullability, legacy-row,
  and scheduler-job inventory from disposable testnet during refactoring, then
  from a verified production backup restore before production migration;
* authoritative Alembic baseline representing the real starting schema;
* one forward migration command and migration test harness;
* production startup changed from schema mutation to read-only version check;
* `apscheduler_jobs` explicitly excluded from application-table migration
  ownership;
* restore runbook with scheduler clearing/reconstruction and measured RPO/RTO.

**Primary audit coverage:** `DB-01`, `FSM-11`, `OPS-02`, `OPS-07`, `FD-12`.

**Exit criteria**

* repository migrations reproduce the inspected schema;
* migration rehearsals run against disposable or restored copies, never first
  against non-disposable production data;
* application startup cannot silently mutate production schema;
* restore cannot replay stale scheduled deliveries.

### WP-01.2 — Define the target schema and invariant ledger

**Status:** `VERIFIED` — bounded target contract and structural validation exist
in `docs/implementation/target_schema_invariant_ledger.md`; PR #253 review
findings were fixed through `4012874`, answered individually, and resolved;
founder merged PR #253 as
`3635abb23fdef88e434cde08d635fc740dabfd3c`.

**Deliverables**

* target tables, foreign keys, enums, partial unique constraints, check
  constraints, and high-value indexes;
* explicit authority for content, lifecycle, deployment, entitlement,
  occurrence, event, feedback, notice acknowledgement, report grants, and
  aggregates;
* classification of derived fields: calculate, snapshot immutably, or remove;
* Redis namespaces limited to transient coordination/session state with TTL;
* explicit deferral for pool unification, broad index tuning, leader election,
  and harmless legacy tables unless evidence makes them necessary.

**Primary audit coverage:** `DB-09…15`, `DB-18…19`, `PRIV-09`, `CONTENT-07`.

**Exit criteria**

* every durable target mechanism has one named database authority;
* no migration introduces a second source of lifecycle or content truth;
* deferred database work is documented rather than accidentally half-built.

### WP-01.3 — Implement the plan-centric lifecycle migration

**Status:** `VERIFIED` — plan/step authority, derived current mode,
transactional evidence backfill, locked/idempotent mutation service, explicit
no-overlap cutover, and disposable PostgreSQL concurrency rehearsal passed;
all review threads were answered and resolved; founder merged PR #254 as
`285d84f571cf8f206e4eed2e511916d86e641ec0`.

**Deliverables**

* FD-08 plan-centric ownership and one derived `current_mode` function;
* normalized plan and step statuses;
* one-current-plan protection per user;
* aggregate-existence checks;
* operation-level locking/conditional transitions and idempotency primitives;
* legacy state remapping, including removal/merge of retired idle states;
* expand → backfill → switch sequence with compatibility tests;
* an explicit contract manifest naming every remaining old reader/writer and
  the later package that removes it; destructive contract steps run only after
  those consumers are gone;
* no synchronized duplicate `User.current_state` authority.

**Primary audit coverage:** `FSM-08…09`, `FSM-11…13`, `DB-02…04`, `FD-08`.

**Exit criteria**

* lifecycle is derived from authoritative plan facts;
* concurrent mutations have one winner;
* migration handles real restored rows and can resume safely;
* old and new application versions have an explicit compatibility boundary;
* inert legacy storage may remain temporarily for compatibility, but no live
  code continues writing it as a second authority.

### WP-01.4 — Establish event, privacy, and deployment primitives

**Status:** `VERIFIED` — focused verification, disposable PostgreSQL migration,
idempotency, concurrency, and direct-insert rehearsal, and GitHub review passed;
founder merged PR #255 as
`22c72fd2e0d1c9ea3401b88be8f473bd0df3e736`.

**Deliverables**

* canonical event envelope/catalogue validation, identity columns, and
  source-operation uniqueness;
* distinct `plan_step_id`, `exercise_id`, `content_version`, deployment,
  environment, and future on-demand occurrence linkage;
* immutable `User.first_seen_at` and deployment chronology;
* deployment, access identity, entitlement, invitation, notice acknowledgement,
  personal feedback, sealed aggregate, and revocable report-grant structures;
* one idempotent personal-event + independent sealed-aggregate write boundary
  that later feature packages can call inside their authoritative operation;
* clear separation between operational events and user-behavior events;
* additive on-demand occurrence table contract, introduced only when B6 is
  implemented;
* migrations that do not backfill invented facts.

**Primary audit coverage:** `DB-05…07`, `DB-11`, `DB-15`, `CONTENT-07`,
`TEL-03…04`, `TEL-13`, `COMP-01`.

**Exit criteria**

* later features can write truthful, idempotent facts without legacy execution
  windows or mixed identifiers;
* B2–B6 do not need to invent local event or aggregate writers;
* migration tests prove null/legacy handling;
* the foundation is functional but does not pretend that feature
  instrumentation, reconciliation, privacy deletion, or reporting are complete.

---

## 8. Block 2 — Target lifecycle and runtime actions

**Status:** `COMPLETE` — WP-02.1, WP-02.2, and WP-02.3 are verified and
founder-merged. The B2 runtime controls use the authoritative lifecycle
boundary; completion/continuation orchestration remains owned by WP-03.5.
**Depends on:** B1 lifecycle authority  
**Objective:** make all plan operations use one atomic lifecycle before adding
new user-facing channels. Completion/continuation orchestration is finalized in
WP-03.5 after the target plan builder and delivery states exist.

### WP-02.1 — Remove dead lifecycle entrances and the schedule-adjustment tunnel

**Status:** `VERIFIED` — bounded deletion, replacement-path regression,
import/reachability proof, full-suite baseline comparison, and GitHub review
passed; founder merged PR #256 as
`82d70bba5703a978f24c873126ab38895b545e8d`.

Remove as complete subsystems, not isolated symbols:

* `SCHEDULE_ADJUSTMENT` dispatcher, handlers, callbacks, keyboards, Redis keys,
  job, state, tests, and `_resume_plan_if_paused`;
* producerless legacy worker-envelope mutation architecture;
* dead first-plan wrapper and retired idle states as part of the lifecycle
  migration;
* unreachable generic FSM guard/commit path once all live callers use the
  target service;
* obsolete `start_plan:` continuation buttons.

**Primary audit coverage:** `SCH-02`, `FSM-01…05`, `FSM-07`, `FSM-10`,
`RT-05`, `LEG-01…02`, part of `LIF-05`.

**Exit criteria**

* no producer, handler, job, state, test, or Redis key can re-enter the retired
  model;
* deletion is supported by import/reachability and regression evidence;
* replacement behavior exists where the target contract requires it.

### WP-02.2 — Build the authoritative lifecycle service

**Status:** `VERIFIED` — focused and expanded acceptance, disposable
PostgreSQL rehearsal, fresh-context local review, and configured GitHub review
passed; founder merged PR #257 as
`103d668aac7b80df4b4428fde2315e16e94d424f`.

Create one backend boundary for:

* current status and remaining-delivery facts;
* plan activation;
* terminal step transitions;
* expiry;
* pause, resume, cancel;
* schedule/time reconciliation;
* plan format switch;
* completion transition and continuation orchestration interfaces.

The service re-reads authoritative state, enforces ownership and entitlement,
serializes conflicting operations, returns structured results, and does not
send ambient Telegram messages from persistence helpers.

**Primary audit coverage:** `LIF-01`, `LIF-09`, `LIF-16…18`, `FSM-06`,
`FSM-09`, `RT-08`, `RT-11…14`.

**Exit criteria**

* all deterministic surfaces call the same service;
* failure cannot be returned as success;
* duplicate/replayed operations return the existing authoritative result;
* external side effects remain observable and retryable.

### WP-02.3 — Complete runtime controls and plan-format behavior

**Status:** `VERIFIED` — focused and PostgreSQL acceptance evidence, independent
local review, and configured GitHub review were completed; the founder merged
PR #258 as `1edf9349c280fe8b5f7098c83c351a8f9235da3a` on 2026-09-25.
The founder accepted one low-impact exact-retry gap as deferred rather than an
MVP merge blocker; this does not claim that path is fixed.

**Scope**

* semantic time validation;
* plan-aware evening-time collection/change;
* correct pause/resume rescheduling and paused-plan completion protection;
* deterministic cancel semantics;
* status derived from real remaining/delivered steps;
* user-requested follow-up only from the accepted aborted state;
* atomic `switch_plan_format` and resolution of the immediate post-continuation
  switch seam;
* outcome-level tests rather than wiring-only mocks.

**Primary audit coverage:** `COACH-01`, `COACH-03…05`, `COACH-11…12`,
`RT-01…08` except `RT-05`, `RT-10…15`, `FSM-06`, `MISC-02` remains deferred.

**Exit criteria**

* invalid state, time, plan type, or context fails before persistence;
* every accepted control has one deterministic backend result;
* no LLM is required to execute or confirm the operation;
* deferred time-picker UI is not accidentally resurrected from legacy code.

---

## 9. Block 3 — Content, plan generation, presentation, and scheduled delivery

**Status:** `VERIFIED` — WP-03.1 through WP-03.5 are founder-merged.
B3 closed on 2026-10-15 with PR #267, merge
`efc5d08647ca6b724d5f5a453fe3be5b5562396a`. This is not a release or beta gate.

**Depends on:** B2 and canonical identity from B1  
**Objective:** make the primary product touchpoint deterministic, versioned,
and reliable without live OpenAI dependency.

**Current founder override — 2026-10-01:** supersedes the historical 2026-09-27
nine-GIF requirement. The catalogue contains nine exercises; only `breathing_sigh`,
`pmr_fist`, and `cold_water_face` require their own approved instructional GIF.
The other six use complete text without required media. DG-08 visual approval
is complete. DG-02 remains open for cold-water eligibility only. Historical
FD-10/FD-16 and the merged 2026-09-27 decision remain traceable in Git history;
[WP-03.1](work_packages/WP-03.1_versioned_content_library.md) owns this override.

### WP-03.1 — Migrate the versioned Content Library

**Status:** `VERIFIED` — founder merged [PR #260](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/260)
on 2026-10-03 as `c76e5489fed7c9db7342f49104a834e2be423328`.
Nine versioned records, three approved GIFs and 45 focused checks are complete;
review findings have recorded fixes or founder dispositions. Runtime GIF byte/hash
checks are removed; DG-02 remains open for cold-water eligibility only.

**Scope**

* implement nine FD-10 records with composite version identity and immutable copy;
* make DB the builder/renderer release authority with exact steps/duration,
  structured requirements and fail-closed review/media gates;
* replace old content in the founder-confirmed zero-user cutover; retain new released versions and snapshots;
* package three approved GIFs unchanged, with digest, approval and alt text;
* allow six complete-text records without GIF; keep cold water medically gated;
* rehearse migration/repeat/failure and safe rollback or forward repair;
* synchronize current content contracts and direct tests.

**Primary audit coverage:** `CONTENT-01…06`, `CONTENT-08…09`, `FD-10`,
`FD-16`, `EOD-03` prerequisite.

**Exit criteria**

* one DB authority supplies exact selected versions to builder and renderer;
* eight eligible records / five eligible `switch` until DG-02 approval;
* three distinct approved instructional files; six intentional text-only records;
* full text independently available when GIF delivery fails (WP-03.3 owns sending);
* version/history semantics, migration failure/repeat and rollback refusal verified;
* independent local review and configured GitHub review before merge recommendation.

### WP-03.2 — Correct deterministic plan generation

**Status:** `VERIFIED` — founder merged [PR #261](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/261)
on 2026-10-07 as `758b119773c62dbbd7f2c5f725cfb6e65f42aaeb`.
Cycle-stable selection, cross-cycle cooldown and non-replay, scheduled-only
provenance, exact content snapshots, and failure-path response checks are complete.

**Scope**

* stable per-cycle discriminator;
* cooldown continuity across cycle boundaries;
* same-cycle deterministic rebuild and next-cycle variation;
* no SHORT→MEDIUM replay of days 1–7;
* `source_exercises` records scheduled exercises only;
* remove decorative weight/adaptation code;
* preserve accepted within-week repetition and `cooldown_days: 1` hypothesis;
* keep runtime variations and behavioral personalization deferred.

**Primary audit coverage:** `PLAN-01…09`, `FD-05`, relevant `DB-09`.

**Exit criteria**

* builder invariants and accepted repetition behavior are explicit in tests;
* no feedback or hidden score changes plan generation;
* created steps snapshot correct content identity/version.

### WP-03.3 — Introduce canonical `ExercisePresentation` and media delivery

**Status:** `VERIFIED` — founder merged [PR #263](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/263)
on 2026-10-08 as `ac3abd3bade3521e0d4328ab1d9555468ae53286`. The AI assistant
context P2 was repaired and independently re-reviewed; all 23 disposable
PostgreSQL acceptance cases passed. The configured GitHub review's sole P2
suggestion to suppress actions on pause was rejected by the founder: WP-03.4
must instead keep an already-delivered exercise actionable through expiry.
DG-03 real-device preview and weak-network verification remains open before
beta. See [the package record](work_packages/WP-03.3_exercise_presentation_media_delivery.md)
for evidence and the [WP-03.4 handoff](work_packages/WP-03.4_start_message.md).

**Scope**

* one structured presentation object shared by scheduled delivery and AI assistant
  context;
* neutral notification preview and in-chat title, duration, exact steps,
  actions, deadline, status, and media metadata;
* escaped and size-bounded Telegram HTML;
* no internal scheduling/category/rationale metadata;
* versioned per-exercise GIF delivery for the three required instructional exercises, with
  complete text fallback;
* complete instructions remain readable with the GIF; a definite GIF-send
  failure falls back to text, while an uncertain send outcome is handed to
  WP-03.4 for reconciliation rather than sending a possible duplicate;
* renderer contains no plan selection or lifecycle ownership.

**Primary audit coverage:** `DEL-01…02`, `DEL-07…08`, `UX-03`, `UX-15…16`,
`FD-06`, `FD-13…14`, `FD-16`.

**Exit criteria**

* exercise presentation uses the same content facts for scheduled delivery
  and assistant context;
* a definite media-send failure attempts the same complete text exercise;
  failure of both sends is reported as failure, never as delivered;
* the send result identifies the actual GIF or text variant and Telegram
  message on success, or reports definite/uncertain failure to WP-03.4;
  WP-03.4 persists the successful `exercise_deliveries` snapshot;
* Telegram text/caption limits and neutral notification previews are checked
  for both variants; device behavior remains subject to DG-03 verification;
* no LLM call is introduced into scheduled delivery (`OPS-12`).

### WP-03.4 — Make scheduled delivery and callbacks reconcilable

**Status:** `VERIFIED` — founder merged [PR #265](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/265)
on 2026-10-10 as `4b064e55b78fa8a6b36d2219e3ea76b95c837b28`.
Final independent local remediation review passed; configured GitHub review of
`884df659231099c7d3c99c5a7438a20d0a4e9eb4` completed without new findings.
The historical-receipt-rescan P1 was accepted, fixed and resolved. Recovery is
failure-driven, isolated and dormant in ordinary successful traffic; pause
preserves delivered actions through their existing deadline. See
[the package record](work_packages/WP-03.4_reconcilable_scheduled_delivery.md).

**Scope**

* bounded send retry and stable source-operation identity;
* durable delivered/retryable/terminal-failure states;
* atomic Done/Skip/expiry transitions and event write;
* same-message visible terminal states through text or media-caption edits;
* completed-only `better / same / worse` feedback linked to content and step;
* pause preserves already-delivered action until deadline; cancel closes it;
* late/duplicate taps return factual state;
* expiry, button removal, and event timing are one lifecycle event;
* restart and Telegram failure reconciliation.

**Primary audit coverage:** `DEL-03…06`, `UX-04…07`, `SEC-07`, `DB-08`,
`FD-06…07`, `OPS-12`.

**Exit criteria**

* transient failure cannot silently lose an exercise;
* callback races accept exactly one outcome;
* telemetry never records an opportunity before confirmed delivery;
* delivery remains functional during OpenAI outage.

### WP-03.5 — Implement durable completion and automatic continuation

**Status:** `VERIFIED` — founder merged [PR #267](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/267)
on 2026-10-15 as `efc5d08647ca6b724d5f5a453fe3be5b5562396a`.
Final candidate `9d6a2f1` passed independent local/category review and configured
GitHub review with no new findings. Acceptance: 431 non-opt-in tests, 66 fresh
disposable PostgreSQL completion scenarios and 13 runtime-control scenarios;
predecessor 88 and migration/concurrency evidence are recorded in the
[package closure](work_packages/WP-03.5_durable_completion.md).

**Depends on:** WP-02.2, WP-02.3, WP-03.2, and WP-03.4.

**Scope**

* remove the two-hour completion trigger;
* detect terminal completed/skipped action quickly;
* use expiry + fixed cron safety net for no-action completion;
* finalize the explicit plan before creating the summary obligation;
* create exactly one same-format successor through the target plan builder for
  the next active day at DAY time;
* schedule the first successor exercise from the completed cycle and the
  user's current working days, timezone and DAY time. Keep continuation
  independent of the summary's scheduled time, delivery and receipt.
* keep summary delivery durable and independently retryable. A late summary
  may show a confirmed future reminder from the current schedule.
* remove dead legacy CTA/copy;
* preserve scheduled-only plan denominator and correct 14-day facts;
* test active completion, no-action expiry, timezone/work-days, duplicates,
  ordering, format-switch interaction, failure, restart, and continuation
  idempotency.

**Primary audit coverage:** `FD-01…02`, `SCH-03`, `LIF-02…08`,
`LIF-10…15`, `LIF-17…19`. Final summary image/payload belongs to WP-07.4.

**Exit criteria**

* old plan closes once, summary obligation exists once, successor exists once;
* successor uses the verified target builder/content identity rather than the
  soon-to-be-replaced legacy generator;
* the successor can deliver on its own schedule even if the summary fails.
* delivery failure never reopens or duplicates lifecycle finalization;
* completion tests express target rather than deprecated behavior.

#### WP-03.5 follow-up — Continue the plan independently of its summary

**Status:** `VERIFIED` for integration in founder-merged
[PR #275](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/275)
(`5700e6d`, 2026-11-18). The [WP-05.1 closeout](work_packages/WP-05.1_integration_closeout.md)
records the evidence and limits. The founder decision on 2026-11-11 supersedes
the summary-first delivery rule and manual recovery accepted for PR #267.

An internal failure in an auxiliary flow must never interrupt the user's
normal product flow. Recovery and incident handling run independently of
user actions and operator acknowledgement.

* Persist the latest successor preparation attempt before generation. Record
  its failure and retry deadline independently of report delivery. A lost
  worker's lease expires and the normal recovery worker retries. The source
  cycle's terminal state and the successor receipt remain authoritative.
* Create and reconcile the successor schedule independently of the summary.
  Remove report-dependent checks from job registration, due scans, send
  claims, expiry and the AI assistant's reminder context. Report retries and
  late receipts must never move the successor schedule or set its pause state.
* Keep the report's retry budget and failure records separate from the
  successor's scheduling work. Retry confirmed transient failures within the
  retry budget. Park exhausted or ambiguous sends as durable report failures
  for operations. Keep confirmed receipts and avoid duplicate sends.
* Retire the user-facing «Продовжити нагадування» recovery and
  `/continue_plan` for this purpose. Reconcile existing active successors
  held by an old report. If their start date has passed, use the next eligible
  delivery window without replaying old reminders. Preserve genuine user
  pauses, abandoned plans, delivered exercises and past delivery receipts.
* Prove a new cycle delivers on time with the previous summary pending,
  retrying, permanently failed, unconfirmed, or confirmed late. Cover a
  restart, an existing held successor, and a genuine user pause. Check the
  actual scheduled job, delivery receipt and the absence of a required
  user action.
* Use WP-08.2 for the exhausted-recovery incident contract and WP-09.2 for
  report-failure queue visibility and alerts. Opening or closing an incident
  has no effect on the successor's delivery.

---

## 10. Block 4 — Access, privacy minimum, onboarding, and deterministic controls

**Status:** `COMPLETE` for integration. The founder closed B4 on 2026-11-07
following the [WP-04.3 merge](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/273).
WP-04.1 through WP-04.3 are integrated. The remaining release acceptance
checks retain their owners and gates in [A43-01…06](work_packages/WP-04.3_acceptance_followups.md).
**Depends on:** B2–B3  
**Objective:** create a trustworthy entry path that remains usable without the
AI assistant model.

### WP-04.1 — Implement deployment, entitlement, and enrollment authority

**Status:** `VERIFIED` — founder merged implementation
[PR #269](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/269)
as `bc2083beb819a0cd142ee7740adee69c1c06cbe6` on 2026-10-21. The final
implementation SHA `5aae8a7` passed independent local Phase C and configured
automatic review without new unresolved findings. See the
[package evidence](work_packages/WP-04.1_deployment_access_authority.md);
the [WP-04.1 start message](work_packages/WP-04.1_start_message.md) is historical.

**Scope**

* organization/deployment/access-identity/entitlement/invitation models;
* isolated founder-issued testnet entitlement;
* production roster import and reconciliation with explicit snapshot/delta
  modes;
* OIDC or verified-email authorization and deployment entitlement check;
* caller authentication, current entitlement/enrollment and target ownership at
  existing user-mutating HTTP boundaries; secure or remove `/user/time-slots`
  in this package, never defer its access gate until privacy cleanup. If retained,
  derive user identity from a verified session or validated signed Telegram
  WebApp payload, authorize ownership and rate-limit the endpoint (`PRIV-10`);
* high-entropy, hashed, expiring, single-use Telegram handoff token;
* atomic redemption, replay/cross-environment rejection, and revocation;
* deployment timezone mode and environment isolation;
* removal of the legacy `newplan_*` entry model.

**Primary audit coverage:** `SEC-10`, `PRIV-10`, `COMP-01`, `COMP-04`, `COMP-06`,
`COMP-08`, `UX-01`, `FD-18`, `MISC-01` pointer.

**Exit criteria**

* no token, Telegram sender, URL parameter, or email string alone grants
  production access;
* testnet and production credentials/data are non-interchangeable;
* roster revocation removes sponsored access without deleting history or
  exposing behavior;
* already-enrolled users resume idempotently;
* no anonymous or cross-user/cross-deployment caller can mutate a schedule,
  even when the requested target user is entitled; a supplied `user_id` or
  `Idempotency-Key` is not caller identity, and revoked/expired callers fail closed.
* a retained time-slot endpoint rejects forged/expired caller proof and enforces
  its rate limit without relying on a query-supplied identity; cross-user denial
  and supported owner requests are covered, errors do not enumerate internal
  user identities, or the removed route is unreachable.

**Access/privacy boundary clarified — 2026-10-15:** protecting or removing the
existing time-slot mutation endpoint is a WP-04.1 exit requirement. The earlier
WP-04.2 line is consolidated here so production enrollment cannot precede its
HTTP access control. WP-04.2 retains privacy/data-rights/report-grant work and
later retirement or minimization of already protected surfaces. `PRIV-10` is
therefore a primary WP-04.1 input and owner in both scope and the audit index;
its verified-session/signed-WebApp and rate-limit requirements move with it.

### WP-04.2 — Implement the minimum privacy and data-rights lifecycle

**Status:** `VERIFIED` — founder merged [PR #271](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/271)
on 2026-10-24 as `55645ec8fe4c0c8eee9ccbe167232c78caf14473`. Final implementation
`9af0ce2` passed configured automatic review with no findings. See
[package evidence](work_packages/WP-04.2_privacy_lifecycle.md); the
[WP-04.2 start message](work_packages/WP-04.2_start_message.md) is historical.
The privacy draft remains unpublished; legal/company terms, hosted historical
log/backup evidence and G1/G3/G4 remain launch gates.

**Scope**

* accurate notice and recorded notice version, bound to deployment;
* support/manual access, export, correction, and deletion request path;
* 90-day retention of AI assistant conversations across PostgreSQL, Redis, and logs;
* account deletion across database, Redis, scheduler, open occurrences,
  personal events, and report grants;
* revocable/expiring bearer grants or retirement of obsolete report routes;
* removal of unused sensitive-looking schema;
* privacy minimization/retirement of remaining legacy HTTP surfaces; caller
  authorization or removal of `/user/time-slots` is already required by WP-04.1;
* Redis cannot become stale business authority.

**Primary audit coverage:** `PRIV-01…05`, `PRIV-08…09`, `DB-16…17`,
`COMP-07`, `UX-13`.

**Exit criteria**

* user-facing privacy wording matches actual behavior;
* one tested deletion request reaches every personal store;
* user-linked telemetry is never described as anonymous;
* company access cannot reach individual or free-text data.

### WP-04.3 — Implement deterministic onboarding and user menu

**Status:** `VERIFIED` for B4 integration. The founder merged
[PR #273](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/273)
on 2026-11-05 as `88d39a4409d78cfba0bc7093cb3528fa5e6a5f5c`.
Reviewed head `dd65797ecdc061702832efc32bdad14924a0cc33` cleared the three
initial P2 findings in an independent full-package re-review. GitHub Codex
review completed on that head with zero findings. Full release acceptance
remains open. See the [execution contract](work_packages/WP-04.3_execution_contract.md)
and [acceptance checks A43-01…06](work_packages/WP-04.3_acceptance_followups.md).
Founder resolved `DG-01` on 2026-10-29: any valid `00:00`–`23:59`, individual
choice with purpose-framed guidance, no company window/configuration for MVP.
The founder approved onboarding, menu and article copy. Current references:
[approved articles](work_packages/WP-04.3_menu_articles_uk.md) and
[local verification](work_packages/WP-04.3_verification.md).

Founder menu clarification 2026-10-31: a contextual Telegram reply keyboard
exposes three helper sections before setup and four sections afterward.
«Вправа зараз» is deferred with B6. Every helper screen during setup offers
return to the exact suspended setup/editor
with retained accepted settings/draft. See the current
[concise menu map](work_packages/WP-04.3_menu_map_uk.md) and
[technical backlog/ownership ledger](work_packages/WP-04.3_technical_backlog.md).
Founder confirmed the G01 active day/timezone editor and lifecycle writer for
WP-04.3 on 2026-11-04. G02 self-service display-name correction and G03 explicit
product feedback are implemented in WP-04.3.

**Scope**

* finish the enrollment web UI and email/code/handoff presentation: approved
  visual identity, responsive layout, only configured provider choices, clear
  states and actionable errors, with privacy wording owned by WP-04.2;
* verify the complete company-link → browser/provider or email verification →
  Telegram journey, including return, expired links/codes and retry;
* canonical `/start` handoff after authorization;
* FD-04 deterministic mechanism-sale onboarding. Founder clarified 2026-11-04
  that setup validates the expected input only and uses fixed step guidance for
  other text. Separate distress/danger classification and crisis responses are
  outside this package;
* collect exact DAY time; founder decision 2026-10-29 defaults to Monday–Friday for
  the first MVP, shown and accepted on schedule confirmation without a separate
  day-selection step; confirm directly creates the first plan, then gives
  the actual first-delivery promise. The later approved copy puts cycle
  duration and controls in the menu/reference sections. The immediate-exercise
  offer belongs to deferred B6. Confirmation
  offers only confirm/change-settings; optional time/day/timezone edits each
  return to the same short confirmation with current values;
* create the first plan through the canonical service;
* confirm the finalized first delivery date/time;
* keep internal slot tags out of user-facing copy;
* deterministic menu for status, next delivery, time, pause/resume/cancel,
  format switch via the existing WP-02.2/WP-02.3 service, privacy/data, support,
  and about. WP-04.3 owns G01 active weekday/timezone changes; reuse the
  existing lifecycle and scheduler reconciliation boundaries;
* already-onboarded, invalid/revoked token, repeat start, and recovery paths.

**Primary audit coverage:** `ONB-01…08`, `UX-12`, `UX-18`, `FD-03…04`.

**Decision gate:** `DG-01` resolved on 2026-10-29 without a company window;
ONB-04's no-hard-range policy is confirmed. `MISC-02` time picker remains
post-MVP. Product-learning aggregates of selected times need a separate WP-07
privacy/reporting contract; WP-04.3 adds no analytics surface.

**Exit criteria**

* onboarding requires no LLM and creates one valid first plan;
* first delivery confirmation uses the actual finalized step;
* product controls work during OpenAI degradation;
* enrollment and bot entry meet the local presentation and transition checks
  in section 2.2.1. Release acceptance for real devices and provider handoff
  requires A43-01 and A43-02 in the owning packages;
* no abandoned plan-parameter UI remains reachable.

---

## WP-SCALE-01 annex — Repair verified bottlenecks in completed packages

**Status:** `VERIFIED` for integration. The founder merged [PR #277](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/277)
on 2026-11-25 (`ef02b63`). The [annex](work_packages/WP-SCALE-01_annex.md) owns
the scope and the [evidence record](work_packages/WP-SCALE-01_evidence.md)
captures the runtime tests and reviewed revisions. Live dependencies and
production capacity remain `NOT_PROVEN`.

---

## 11. Block 5 — AI assistant integration and bounded agency

**Status:** `VERIFIED` for integration. WP-05.1–05.4 are complete.
The founder closed B5 by merging [PR #283](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/283)
on 2026-12-23 (`7b176a2`). Device and release-load acceptance remains in WP-09.4.

**Depends on:** canonical services from B2 and access/context from B4  
**Objective:** make the AI assistant reactive, grounded, secure, and non-essential to core
product operation.

Use **ШІ-асистент LY Workday** in Ukrainian and **LY Workday AI assistant**
in English. Use this role name in product copy, prompts, and current
internal documentation. Audit IDs and historical evidence retain their
original references.

### WP-05.1 — Build canonical AI assistant context and plan-aware tool exposure

**Status:** `VERIFIED` for integration in founder-merged
[PR #275](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/275)
(`5700e6d`, 2026-11-18). See the [closeout and evidence limits](work_packages/WP-05.1_integration_closeout.md).

**Scope**

* provide current mode, plan type, cycle day, remaining delivery days,
  completed and total exercise counts for the current cycle, and entitlement.
* include the current daytime setting, configured MEDIUM evening time,
  selected weekdays, timezone, and the next scheduled reminder in local time
  or its availability state. Share the next-reminder lookup with the menu.
  Explain known reminder blockers and guide users to available menu actions.
  Keep past delivery diagnosis separate. For missing product information,
  state the limit and direct the user to «Підтримка» in the menu.
  Include the user's saved form of address when available.
  The WP-03.5 follow-up removes report-related reminder blockers. Use the
  participant-facing reason from WP-08.2 when its emergency-only incident
  contract is implemented; this future requirement is not a WP-05.1 claim.
* validate the pending first-evening-time action against the current plan and
  persisted MEDIUM intent before offering the tool and again before execution.
* expose tools for the current authoritative mode, plan and action
  prerequisites. Retry tools require eligible receipts and current action
  types. While a finished active cycle is awaiting automatic continuation,
  expose read-only plan status. A question about the next exercise leaves the
  plan untouched.
* include the WP-03.5 continuation changes in independent review. Trace the
  last terminal action through normal delivery, report failure, scheduler
  recovery and the next user turn. Verify failure isolation across users.
* ground exercise explanations in the canonical ExercisePresentation for the
  latest confirmed delivery on the user's local day.
* re-authorize tool and arguments at execution time;
* keep unsupported states and retired tools out of the registry;
* reconcile the existing AI assistant prompt/PR work against current FD authority
  before merging anything.

**Primary audit coverage:** `COACH-07…08`, `RT-03…04`, `SEC-05`.

### WP-05.2 — Implement the bounded tool-result loop

**Status:** `VERIFIED` for integration. The founder merged
[PR #279](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/279)
on 2026-12-03 as `a21fe33`. See the [implementation contract](work_packages/WP-05.2_start_message.md)
and the [verification record](work_packages/WP-05.2_evidence.md#закриття-інтеграції).

**Scope**

* at most one allowlisted tool call per user turn; a factual answer may need
  no tool call;
* strict structured backend result, rendered directly by the backend for the MVP;
* deterministic messages for malformed calls, execution failures, and incomplete
  model replies;
* no recursive tool chain.
* add bounded, user-scoped PostgreSQL reads for confirmed exercise deliveries
  and outcomes by local day or limited period, canonical instructions for a
  selected exercise, exercise feedback by exercise and date or period, and
  factual counts for the previous cycle. When summarizing exercise feedback,
  count missing feedback separately. The completion report format remains
  in WP-07.4.
* consolidate duplicate access reads in the Coach request and tool paths.
  Start with the repeated access and notice snapshot in `get_plan_status` and
  the overlapping entitlement checks within pause and delivery-time changes.
  Preserve current entitlement at execution, revocation during the model turn,
  notice acknowledgement, plan-state checks, and the final Telegram send guard.
  Compare SQL statement counts before and after on supported Coach paths.
* resolve an explicit Telegram Reply to the referenced message in the current
  user's chat and pass verified context with the initial model request. Cover
  user and AI assistant messages, delivered exercises, and completion summaries.
  Mark missing or unverified references as unavailable.
* accept a photo or screenshot with an optional caption in one Coach request.
  Photo turns return text. Retain the caption and response as text, without
  retaining the image file in the application's conversation history.

Semantic search of old chat, automatic selection of earlier photos by meaning
or position, album analysis, and automatic recovery of expired action intent
remain in the backlog. Sequential multi-tool requests in one Coach turn are
also deferred. Revisit them after the pilot shows repeat use and real requests
that need multiple operations. Put Telegram voice message transcription in the
high-priority post-MVP backlog. Revisit it once participants return and short
voice messages are a demonstrated need. The first version should turn voice
messages into Coach text input and return a text reply.

**Primary audit coverage:** `COACH-09`, `RT-09`, `UX-11`.

### WP-05.3 — Add failure, privacy, concurrency, and cost boundaries

**Status:** `VERIFIED` for integration. The founder merged
[PR #281](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/281)
on 2026-12-16 as `2cb526e` from head `de72584`. See the
[contract](work_packages/WP-05.3_start_message.md) and
[integration evidence](work_packages/WP-05.3_evidence.md#закриття-інтеграції).
WP-09.4 owns device and release-load acceptance.

**Scope**

* deterministic unsupported-input and OpenAI-outage responses;
* `store=False` and minimized request payload;
* migrate remaining technical identifiers for the AI assistant before beta.
  Cover the model setting (`COACH_MODEL`), persisted identifiers such as
  `coach_persona`, `coach_message_id`, and `coach_quality`, telemetry labels,
  tooling, and references in active documentation. Verify release
  compatibility and preserve existing records and audit references.
* privacy-safe token, model, latency, outcome, and cost telemetry. Record one
  outcome per Coach turn and the constituent provider-call outcomes. Distinguish
  incomplete generation by provider reason, provider timeout or error,
  rejected tool calls, backend action failure, and fallback replies. Keep
  retries and call counts distinct from turn counts. Aggregate counts and
  rates over time against total turns or calls as appropriate. Exclude message
  content and tool arguments. WP-09.2 uses these operational signals for alerts;
* founder-only view by user and period with AI assistant message count, model-call
  count, and estimated total cost. Show each message's total and constituent
  calls with model, uncached input, cache reads and writes where applicable,
  output tokens, latency, and outcome. Record the rate used for the estimate.
  Mark missing usage or cost as unknown. Exclude message content;
* before beta, measure 20–30 synthetic AI assistant messages with the configured
  beta model and prompt. Cover short and long chat history, stable repeated
  prefixes, changed tool sets, and turns with and without a backend tool.
  Report observed cache reads and writes where available, cost per call and
  per message, and the total. Verify that the founder view reconciles to
  recorded provider usage;
* the initial rehearsal compared the configured model with Sol 6. After
  reviewing paired Coach answers, the founder approved GPT-6.1 Terra at low
  reasoning effort with the shorter prompt and context for the first pilot
  on 2026-12-10. Keep the model in configuration. Use the WP-05.4 suite for
  behavior comparison
  and WP-09.3 for the release decision and rollback procedure.
* one in-flight AI assistant worker per user and bounded admission. Preserve
  Telegram menu and exercise actions when Coach workers are full. Cover the
  WP-05.2 case where two Coach turns occupy both slots for one participant
  while the second response waits to be sent in that chat;
* measure arrival to the model request, the validated tool decision when used,
  backend work, and Telegram send acknowledgement. Measure device arrival
  separately;
* FD-17 flood limits, timeout, retry, global cost circuit breaker, and neutral
  refusal;
* optional per-participant UTC-day Coach limit. For the first pilot, include
  10 turns per participant for 100 participants and a separate daily
  cost breaker. Menu and exercise controls remain available once the Coach
  limit is reached. Paid credits, tenant-level budgets on a shared database,
  and a multi-pilot operator dashboard are follow-up work;
* close interrupted Coach turns on participant ingress, preserve recorded
  provider charges, and free unused daily quota. Recovery of plan timers is
  event-driven and also checks durable pending work once at startup;
* security-safe logs and prompt/tool adversarial tests;
* DG-04. The assistant directs unanswered product questions to the existing
  «Підтримка» menu. It makes no escalation promise. The founder deferred a
  separate escalation channel on 2026-12-03.
* founder-controlled assistant availability per deployment for groups with and
  without the assistant. Existing deployments retain their current behavior.

**Primary audit coverage:** `COACH-10`, `PRIV-03`, `SEC-04…06`, `UX-08`,
`FD-17`.

### WP-05.4 — AI assistant acceptance and regression suite

**Status:** `VERIFIED` for integration in founder-merged [PR #283](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/283)
(`7b176a2`, 2026-12-23). See the [acceptance evidence and limits](work_packages/WP-05.4_evidence.md#закриття-інтеграції).

Verify resolved and preserved behavior as well as new work:

* paused-status display and state-filtered registration remain correct;
* runtime validations and structured soft failures;
* wrong-state, cross-user, malformed-time, fabricated-tool, cancellation-
  consent, tool-result, outage, overflow, timeout, and cost-breaker cases;
* preserve menu, exercise callbacks and scheduled delivery during slow model
  work and Telegram sends;
* verify the deployment switch, deterministic busy responses, interrupted-turn
  quota recovery and the absence of repeated provider calls on replay;
* AI assistant does not browse, access files, execute arbitrary code, or become the
  authority for lifecycle success.

**Primary audit coverage:** `COACH-01…12` including resolved `COACH-02` and
`COACH-06`; `RT-15` outcome proof.

**Block exit criteria**

* deterministic menu/product delivery work without OpenAI;
* AI assistant can only request authorized bounded operations;
* no failed backend action is voiced as success;
* usage/cost is observable without storing conversation content.

---

## WP-SCALE-02 annex — Scheduled delivery and participant interaction capacity

**Status:** `READY` for baseline diagnosis. Mandatory after B5 and before B7.
The [annex](work_packages/WP-SCALE-02_annex.md) owns scheduled-delivery and
participant-action throughput, and the visible correctness of Coach replies
when an exercise result changes during the turn. Use 50 and 100 concurrent
exercise actions for the B7 gate. Larger waves are exploratory. WP-09.4 owns
verification on the pinned release artifact with live transport and devices.

---

## 12. Block 6 — Independent exercise-on-demand channel

**Status:** `DEFERRED` outside MVP since 2026-12-06. WP-06.1…06.3 are
backlog specifications. The pilot focuses on scheduled delivery and whether
participants return to the scheduled exercises.

**Depends on:** B1, B3, B4, and B5 tool loop

**Objective:** implement FD-19 without coupling voluntary requests to plan
lifecycle or corrupting scheduled-channel evidence.

Founder product revision 2026-10-30: user-facing name is **Вправа зараз**.
Offer it directly after successful setup/first-plan scheduling and retain the
same action in the deterministic menu. Both enter the same B6 occurrence
service; no separate onboarding demo, plan step zero, schedule mutation or
automatic unsolicited exercise. The post-setup offer is optional, with neutral
copy and no assumed tension or promised one-minute relief. This revises FD-04's
base-version no-demo decision specifically after setup completion. This
onboarding and menu design applies when the deferred B6 work resumes.

### WP-06.1 — Add the occurrence aggregate, service, and selector

**Status:** `DEFERRED` outside MVP.

**Scope**

* additive `on_demand_request` table, constraints, indexes, repository, and
  lifecycle service;
* one-open request invariant and stable source-operation identity;
* selected exercise/content/presentation snapshot before delivery;
* equal-probability random selection with immediate-repeat exclusion only;
* five eligible launch records; approved cool water becomes sixth;
* fail closed with fewer than two eligible records;
* no plan, FSM, scheduler-plan, or Redis business mutation.

### WP-06.2 — Add command and AI assistant entry, delivery, callback, and expiry

**Status:** `DEFERRED` outside MVP.

**Scope**

* deterministic command-menu entry before catch-all text;
* `Вправа зараз` button on successful onboarding completion over that same
  service, with truthful source attribution and no fake/live dead-end button
  before its backend is available;
* explicit-intent AI assistant tool over the same service;
* availability after onboarding in active, paused, and no-plan modes and
  outside work schedule;
* canonical media/text delivery;
* 30-minute deadline, atomic complete/skip/expiry, visible terminal state;
* bounded retry, restart recovery, GIF fallback, and delivery-failure handling;
* simultaneous scheduled and on-demand delivery without lifecycle collision.

### WP-06.3 — Add on-demand events, privacy hooks, and reconciliation

**Status:** `DEFERRED` outside MVP.

**Scope**

* canonical requested/delivered/delivery-failed/completed/skipped/expired and
  feedback events;
* occurrence/source/content/version/variant linkage through the WP-01.4 event
  and sealed-aggregate boundary;
* personal retention/deletion and complete exclusion from company channel
  reporting;
* seeded reconciliation across DB state, events, aggregates, restart, and
  failure paths;
* one independent completion-count query contract consumed later by WP-07.4;
  B6 does not render the final cycle summary or founder analytics.

**Primary audit coverage for B6:** `EOD-01…12`, `FD-19`.

**Backlog acceptance criteria**

* command and AI assistant use one service and differ only by entry surface;
* duplicate requests/taps create one occurrence and one behavioral outcome;
* plan and on-demand persistence remain independent;
* delivery failure is not counted as user inactivity;
* company output cannot expose exercise channel or individual behavior;
* the complete EOD required test matrix in the audit passes.

---

## 13. Block 7 — Telemetry, aggregation, cycle summary, and founder reporting

**Status:** `NOT STARTED`  
**Depends on:** authoritative MVP feature paths from B2–B5 and WP-SCALE-02 annex closure

**Objective:** make beta evidence truthful, privacy-bounded, and reconcilable.

### WP-07.1 — Complete feature instrumentation and event reconciliation

**Scope**

* use and harden the WP-01.4 event envelope/catalogue and source-operation
  idempotency boundary rather than creating a second logger;
* verify plan, step, exercise, content, deployment, and environment linkage;
* instrument deployment and onboarding funnel;
* authoritative delivery, expiry, callback, runtime-action, continuation,
  and AI assistant-turn events;
* separate operational failures from user behavior;
* remove legacy streak, compensation, engagement, inferred-failure, and
  adaptation event consumers;
* conservative first-seen backfill.

**Primary audit coverage:** `TEL-01…11`, `TEL-13`, `COMP-02`.

### WP-07.2 — Implement canonical metrics and restricted founder view

**Scope**

* eligible → authorized/invited → enrolled → onboarded → first delivery → first
  response funnel;
* working-day D1/D3/D7 and explicit denominators;
* cycle coverage, task outcome, feedback, next-cycle response;
* response latency derived from linked delivery/callback facts;
* operational reliability view separate from behavior;
* raw `n`, cohort/window dates, delivery failures, and seeded reconciliation;
* founder-only report/CSV without conversation/free text.

**Primary audit coverage:** `TEL-14…15`, remaining measurement outcomes of
`TEL-01…13`. `EOD-12` stays with B6 backlog acceptance.

### WP-07.3 — Complete independent aggregation and personal deletion

**Scope**

* verify and complete the WP-01.4 personal-event + sealed independent-aggregate
  operation across every feature source;
* contributor uniqueness without a reversible user join;
* account deletion removes personal data but not an already sealed aggregate
  contribution;
* 100-eligible / 50-contributor centralized company gate;
* no team, office, channel, exercise, feedback, AI assistant, or small-group slices;
* aggregation and deletion race tests.

**Primary audit coverage:** `PRIV-06…07`, `TEL-12`, `FD-09`.
`EOD-10` stays with B6 backlog acceptance.

### WP-07.4 — Replace the legacy report with deterministic cycle summary

**Scope**

* application-rendered Telegram image and factual text fallback;
* scheduled numerator/denominator and correct 7/14-day day-level facts;
* report scheduled counts. A separate on-demand count belongs to future B6
  reporting acceptance;
* next delivery/continuation facts from authoritative lifecycle;
* own the product decision on cycle-summary timing. Give the automatic
  summary its own delivery window before the first exercise of the next
  cycle. Decide the minimum gap, acceptable local hours, whether weekends
  and other non-working days are eligible, and what to do when an early
  exercise or a late retry leaves no suitable window. Finalize the rule in WP-07.4
  and apply it to the WP-03.5 reporting path. The successor follows the
  participant's exercise schedule regardless of summary delivery;
* delivery durability/idempotency and retirement of obsolete evaluative HTML
  path, CTA, streak, persona, adaptation, and long-lived bearer link.

**Primary audit coverage:** `FD-15`, `LIF-14`, `UX-14`, `PRIV-08` as applicable.
`EOD-09` stays with B6 backlog acceptance.

**Block exit criteria**

* seeded plans/events/aggregates reconcile exactly;
* no metric claims observed execution, wellbeing, burnout, productivity, or
  causality;
* MVP reporting denominators are derived from scheduled exercise facts;
* company report boundary is enforced in schema/query tests;
* founder view is sufficient to interpret beta without direct DB archaeology.

---

## 14. Block 8 — Legacy closure, security hardening, docs, and tooling

**Status:** `NOT STARTED`  
**Depends on:** replacement paths from B2–B5 and B7

**Objective:** remove contradictory active context and harden the release
surface after target behavior exists.

### WP-08.1 — Complete legacy removal

Follow the audit's removal-ordering index and verify both producers and
consumers. Remove:

* re-engagement, pulse, snapshot, persona, streak, comeback, silence, quotation,
  adaptation, and `adapt_suggest` paths;
* `AIPlanVersion` after its last adaptation writer is removed;
* dead modules/symbols and their test-only legacy fixtures;
* retired plan draft preview/actions and old deep-link tail;
* `FailureSignal` and inference model;
* obsolete user-facing report routes and documentation;
* remaining Redis legacy namespaces.

`MORNING` remains frozen internal metadata until a founder decision says
otherwise. Do not scatter new behavior around it.

**Primary audit coverage:** `SCH-01`, `SCH-04…06`, `UX-09…10`,
`LEG-03…04`, `TEL-09`, `DB-10`, remaining `RT-05` inventory.

### WP-08.2 — Harden dependencies, container, configuration, and incident controls

**Scope**

* exact dependency lock and reviewed SCA results;
* deliberate base-image pin, non-root runtime, final image scan;
* one typed configuration contract and fail-closed startup;
* security event taxonomy and privacy-safe logging;
* emergency controls for AI assistant, scheduled delivery, and deployment;
  these are exceptional incident safeguards, not a routine product flow;
* require a participant-facing reason when an operator exceptionally disables
  delivery for a deployment. Enforce it in the operator panel and backend. Save the
  reason and switch change together, audit the operator and time, and expose
  the reason to the AI assistant for that deployment. Use an explicit
  pre-launch reason when initializing a new disabled deployment. Use approved
  participant-facing wording and keep internal incident details out of the
  model context. Before rollout, require operators to confirm and record a
  reason for each existing disabled deployment.
* alert destinations and credential-rotation paths;
* common exhausted-recovery incident contract: durable unresolved work,
  per-mechanism retry window, parking reason, explicit operational restart,
  deduplicated owner notification and recovery acknowledgement;
* founder-owned incident runbook and one rehearsal;
* accepted exceptions recorded with review date.

**Primary audit coverage:** `SEC-08…09`, completion of `SEC-01…03`,
`COMP-09` shared controls.

### WP-08.3 — Synchronize documentation, website, and development tools

**Scope**

* remove/archive stale product and architecture documents from active AI
  context;
* finalize Product Contract after core implementation stabilizes;
* synchronize Product Maps, public website, privacy language, name, claims,
  enrollment, and company-report boundary;
* finish the existing public website's buyer-facing presentation and approved
  contact/next-step transitions under section 2.2.1; links and claims match the
  actual enrollment, product and support paths;
* retire or rebuild devtools/smoke/stress utilities for the target lifecycle;
* exclude unapproved development tooling and R&D from production artifact;
* preserve history in Git rather than live contradictory files.

**Primary audit coverage:** `MISC-03…06`, `CONTENT-08`, `UX-13`, `FD-13`.

**Exit criteria for B8**

* no rejected product subsystem remains reachable;
* active docs no longer teach obsolete architecture to humans or AI;
* image and dependency scans are reviewed;
* operational tools exercise the target model only.

---

## 15. Block 9 — Full-system verification and isolated testnet release

**Status:** `NOT STARTED`  
**Depends on:** MVP implementation from B1–B5, B7 and B8

**Objective:** prove the exact release artifact works under normal, failure,
restart, and recovery conditions.

### WP-09.1 — Establish the canonical release test and CI baseline

**Scope**

* clean dependency install;
* complete test collection with no production credentials;
* unit, PostgreSQL, Redis, migration, scheduler, renderer, Telegram callback,
  lifecycle, privacy, event, and integration tests;
* Docker startup tests and canonical smoke entry;
* repeatable CI workflow using the same commands;
* test inventory showing which audit findings each high-value scenario proves.

**Primary audit coverage:** `OPS-05`, all stale-test cross-references.

**Concrete WP-04.3 test acceptance:** implement automated **A43-03**
(persistent-jobstore failure/retry/restart) and **A43-05** (DST/calendar edit/
concurrent delivery) from [the acceptance scenarios](work_packages/WP-04.3_acceptance_followups.md).
Both must run successfully in the canonical suite, with DB/job/delivery-receipt
assertions. Mock-only scheduler or timezone-only unit tests do not close them.
Record executable test references for WP-09.4's exact-artifact rerun.

### WP-09.2 — Implement runtime supervision, health, and monitoring

**Scope**

* one lifecycle supervisor for polling, HTTP, scheduler, and dependencies;
* retained task handles, graceful SIGTERM order, bounded drain, and non-zero
  incomplete shutdown;
* `/live`, truthful `/ready`, `PORT`, schema/dependency checks;
* polling/scheduler heartbeat, overdue backlog, delivery failure/retry,
  dependency health, restart, backup age, and cost-control alerts;
* privacy-safe alert payloads and named response owner;
* connect exhausted recovery windows to the WP-08.2 incident contract, including
  notification delivery/retry, external failure detection and environment
  isolation; ordinary cache TTL or product expiry is not itself an incident.
* surface exhausted and unconfirmed completion reports in the operational
  failure queue. Give operations the report state and failure reason.
  Successor exercise delivery continues independently.
* expose overdue automatic continuation by source cycle and distinguish an
  unattempted continuation, an observed attempt, and an actionable failure.
  Durable evidence is required before telling the user that preparation is
  in progress. Keep observability and alerts independent of automatic recovery.
* flag provider model deprecations, pricing changes and regressions as
  triggers for the WP-09.3 model review.

**Primary audit coverage:** `OPS-03…04`, `OPS-09`, `DB-20`, `COMP-09`.

### WP-09.3 — Produce one reproducible release artifact and recovery contract

**Scope**

* Docker-only build/start declaration and checked Railway manifest;
* Git SHA, image ID, schema, config, and content version release provenance;
* one replica, controlled stop-old/start-new non-overlapping deployment;
* current backup and manual pre-change backup;
* compatible code rollback vs forward fix vs destructive restore decision tree;
* scheduler reconstruction after restore;
* run model promotion and rollback as specified by the standing
  [AI assistant model maintenance procedure](../deployment/ai_assistant_model_maintenance.md).
  This package verifies release mechanics. The operations owner keeps the
  calendar and decision log after the package closes.
* testnet and production built from the same release behavior with disjoint
  stores and credentials.

**Primary audit coverage:** `OPS-01`, `OPS-06…08`, completion of `FD-12`.

**Concrete WP-04.3 rehearsal acceptance:** prepare executable **A43-04**
stop-old/start-new and rollback/restore/job-reconstruction steps in the release
contract. WP-09.4 must execute them in isolation and retain writer non-overlap,
artifact/schema and scheduler evidence; a written runbook alone is not PASS.
See [the acceptance scenarios](work_packages/WP-04.3_acceptance_followups.md).

### WP-09.4 — Run testnet acceptance, device QA, drills, and capacity tests

**Scope**

* complete the first [AI assistant model review](../deployment/ai_assistant_model_maintenance.md)
  before the testnet release if it precedes the scheduled review. Retain the
  decision and the tested model configuration in the release evidence.
* real iOS and Android notification preview and Telegram journey;
* reconcile the section 2.2.1 touchpoint inventory and rendered evidence across
  packages; exercise browser/email/Telegram transitions and representative
  buyer/champion paths, including failure, return and recovery states;
* enrollment → onboarding → delivery → complete/skip/feedback → expiry → time
  change → pause/resume/cancel → AI assistant/tool → summary → continuation;
* duplicate tap/update and stale callback;
* Telegram timeout, GIF failure, OpenAI outage, Redis outage, database outage,
  SIGTERM during delivery, restart between side effects, and restored database;
* rerun the [WP-SCALE-02 scenarios](work_packages/WP-SCALE-02_annex.md) on the
  pinned release artifact. Record delivery cohort size, concurrent actions,
  and live transport latency separately;
* delivery burst at twice the largest expected launch cohort;
* exact release checklist with recorded evidence.

**Primary audit coverage:** `UX-02`, `UX-04`, `UX-17`, `OPS-10…11`, all
cross-domain beta acceptance requirements.

**Concrete WP-04.3 exit evidence:** execute and retain **A43-01/A43-02**
on real iOS and Android with actual configured email/OIDC and Telegram return;
run **A43-03/A43-05** from WP-09.1 on the pinned release artifact and execute
**A43-04** from WP-09.3. Use the steps, expected results and evidence requirements
in [the acceptance scenarios](work_packages/WP-04.3_acceptance_followups.md).
Keep any unexecuted/failed row open; author adapters, source review or a merge
do not close these acceptance requirements or Gate G3.

### Block 9 Go/No-Go

The founder reviews the completed release checklist. A release does not proceed
because most tests passed; every failed gate has an explicit No-Go, correction,
or documented founder exception that does not violate a privacy/security/legal
boundary.

### Main integration gate — explicit and not memory-dependent

`main` remains the stable release branch while implementation accumulates on
`implementation/pre-mvp`. The transition is a required Block 9 closeout action,
not an informal task to remember later:

1. WP-00.4 records which Git branch, if any, each Railway environment watches
   and ensures that merging `main` cannot accidentally launch company
   production.
2. WP-09.3 pins the exact release-candidate Git SHA and reproducible artifact.
3. WP-09.4 and Gate G3 must pass against that exact SHA.
4. A reviewed PR is created from `implementation/pre-mvp` to `main`; CI and the
   release diff must pass with no unrelated or unverified package.
5. Only after an explicit founder Go decision does the founder manually merge
   the verified SHA to `main`; the resulting release is then tagged as the
   release of record.
6. The merge, tag, source SHA, resulting `main` SHA, and post-merge verification
   are written into the release checklist. They may also be copied into the
   private founder daily log, but that copy is optional.

Block 9 cannot be marked complete while the verified release exists only on the
implementation branch. Block 10 deploys the tagged release-of-record; it does
not introduce unreviewed application changes during production launch.

---

## 16. Block 10 — Company production gate and controlled launch

**Status:** `NOT STARTED`  
**Depends on:** verified B9 testnet release and Gate G4  
**Objective:** launch the first company deployment without improvising access,
privacy, support, measurement, or recovery.

### WP-10.1 — Close legal, commercial, and deployment facts

**Scope**

* legal roles, notice, contracts, subprocessor facts, and DPIA determination;
* replace the founder-authorized temporary policy reader asset
  `app/assets/privacy_policy_uk.md` at `/enroll/privacy-policy` with the final
  approved policy, keeping the enrollment link and bot policy consistent;
* founder decision, 2026-12-10. Keep optional sharing of API inputs and outputs
  with OpenAI disabled for the pilot project and verify that setting before
  sending participant traffic;
* organization/champion/support owner;
* pilot start/end, observation window, renewal boundary, free/paid status and
  pricing basis without building speculative billing;
* launch roster version and `eligible_count_at_launch`;
* timezone mode, notice version, channel, language/device baseline;
* written pilot question limited to activation and product interaction;
* exact post-pilot company output and end-of-pilot behavior.

**Primary audit coverage:** `COMP-03`, `COMP-05`, `COMP-07`; pilot pricing
remains the recorded open founder decision.

**Concrete policy acceptance:** close **A43-06**: approved full policy actually
replaces the enrollment draft, bot/document references agree, and deployment
notice pin/ack behavior is tested. Retain version/digest and rendered/receipt
evidence; see [the acceptance scenarios](work_packages/WP-04.3_acceptance_followups.md).

### WP-10.2 — Complete the per-deployment launch checklist

Run and retain the full 27-point Company Deployment Checklist from the audit,
including:

* roster preview/acceptance and bidirectional reconciliation tests;
* OIDC/email fallback and neutral failure tests;
* one-time token and log-leak tests;
* testnet real-phone smoke path;
* corporate device/network reachability;
* company-specific buyer/HR/champion instructions, invitation links and
  employee entry/return/support transitions meet section 2.2.1; no technical
  placeholder, unavailable provider button or unowned next step remains;
* deployment-scoped pause and incident owner. Rehearse the operator SOP.
  Require a participant-facing reason before disabling delivery, verify
  the AI assistant can explain it, and verify resumption in the same
  deployment. Share a resumption date only when one is confirmed.
* production/testnet separation;
* champion announcement and support path.

**Primary audit coverage:** `COMP-09…10`, `SEC-10`, `FD-18`.

**Concrete company acceptance:** rerun the company-specific **A43-02** entry/
return/failure path and verify **A43-06** actual document links and notice pin.
Retain real corporate device/network/provider evidence for the named deployment;
do not inherit these results solely from the generic testnet run.

### WP-10.3 — Execute the controlled production release

**Scope**

* record release manifest and Go decision;
* verify the deployable artifact resolves to the tagged, reviewed `main`
  release-of-record created at the Block 9 Main integration gate;
* create fresh pre-migration backup;
* run rehearsed forward migrations once;
* stop old owner, start exact new artifact, verify `/ready` and no overlap;
* run production-safe smoke without behavioral test pollution;
* open enrollment only after operational verification;
* keep rollback/restore and kill switches immediately reachable.

**Concrete cutover evidence:** record the authorized production execution of
**A43-04** using the rehearsed WP-09.3 contract: old writer stopped before new
writer starts, exact approved artifact/schema, readiness/smoke and job/receipt
consistency. This is in addition to, not a substitute for, isolated rehearsal.

### WP-10.4 — Monitor launch and close the deployment round

**Scope**

* D1/D3/D7 founder review of the canonical funnel;
* distinguish denial, non-redemption, delivery failure, blocked bot, timezone
  error, and product non-use;
* record abnormal weeks and incidents;
* roster-reconciliation reminders and overdue alerts without auto-revocation on
  missing input;
* deployment retrospective before the next company;
* produce the one permitted post-pilot company summary only if the 100/50 gate
  is met.

**Primary audit coverage:** remaining `COMP-01…10`, `FD-09`, relevant
`TEL-01…15` and `OPS-09…11` release evidence.

---

## 17. Open decision gates

These are not new Founder Decisions. They are named points where implementation
must pause for founder, medical, legal, or device evidence rather than invent a
policy.

| Gate | Needed by | Required decision/evidence | Default while open |
|---|---|---|---|
| `DG-01` | WP-04.3 | Closed 2026-10-29: founder confirmed any valid `00:00`–`23:59`, individual choice with workday guidance; no company window/configuration for MVP | Shared clock validation; company-window hypothesis deferred |
| `DG-02` | WP-03.1 | Cool-water medical review and asset approval | Exclude cool water from eligible content |
| `DG-03` | WP-03.3 / WP-09.4 | Real-device preview choice, e.g. `Пауза` vs `Перерва` | Keep copy provisional and neutral |
| `DG-04` | WP-05.3 | Resolved 2026-12-03. Remove promises of escalation. Use the existing «Підтримка» menu for participant-initiated contact. | Separate escalation deferred |
| `DG-05` | WP-08.1 | Remove `MORNING` or retain one frozen guarded definition | Keep frozen; add no new behavior |
| `DG-06` | WP-10.1 | First pilot pricing and unit of sale | Build no billing system |
| `DG-07` | Gate G4 | Legal roles, notice, contract, cross-border, DPIA determination | No company production launch |
| `DG-08` | WP-03.1 | Closed: three instructional GIFs approved 2026-10-01 and packaged/versioned in founder-merged PR #260 | Only the three instructional records require media; six others are text-only |

---

## 18. Explicitly deferred or out of scope

The implementation program must not silently add:

* behavioral adaptation, inferred traits, personalization, churn prediction, or
  hidden future-cycle changes;
* exercise levels, unlocks, runtime variations, or catalogue expansion to
  rescue retention before beta evidence;
* time picker, Mini App, general persistent-keyboard redesign (except the
  bounded contextual menu approved for WP-04.3 on 2026-10-31), user-browsable catalogue, or
  workflow/calendar/IDE triggers;
* Slack, WhatsApp, native app, or speculative channel adapters;
* company dashboard, live analytics, team/office slices, individual employer
  view, or wellbeing/productivity/ROI claims;
* D14/D30 automatic verdicts, causal channel claims, or statistical confidence
  unsupported by the cohort;
* multi-replica scheduler, leader election, message broker, universal workflow
  engine, data warehouse, vector store, or broad Redis redesign;
* PITR, zero-downtime deployment, or universal outbox framework unless real
  beta requirements justify them;
* automated billing before the first pilot pricing decision;
* clinical/medical product claims or crisis services that do not exist.

`MISC-02` time-picker UX is explicitly Phase 3/post-MVP. Deferral is not a
license to keep its rejected legacy predecessor.

---

## 19. Audit coverage ownership matrix

This matrix assigns every numbered finding to a primary implementation owner.
Cross-package dependencies remain in the package descriptions above.

| Finding area | Primary package ownership |
|---|---|
| Scheduler `SCH-01…06` | WP-02.1: `SCH-02`; WP-03.5: `SCH-03`; WP-08.1: `SCH-01`, `SCH-04…06` |
| Lifecycle `LIF-01…19` | WP-02.2: `LIF-01`, `LIF-09`, `LIF-16…18`; WP-03.5: `LIF-02…08`, `LIF-10…13`, `LIF-15`, `LIF-19`; WP-07.4: `LIF-14` |
| Onboarding `ONB-01…08` | WP-04.3: `ONB-01…08` |
| AI assistant `COACH-01…12` | WP-02.3: `COACH-01`, `COACH-03…05`, `COACH-11…12`; WP-05.1: `COACH-07…08`; WP-05.2: `COACH-09`; WP-05.3: `COACH-10`; WP-05.4: resolved/preserved `COACH-02`, `COACH-06` |
| Plan generation `PLAN-01…09` | WP-03.2: `PLAN-01…09` |
| Delivery `DEL-01…08` | WP-03.3: `DEL-01…02`, `DEL-07…08`; WP-03.4: `DEL-03…06` |
| Runtime tools `RT-01…15` | WP-02.1: `RT-05`; WP-02.3: `RT-01…04`, `RT-06…08`, `RT-10…15`; WP-05.2: `RT-09` |
| Lifecycle/FSM `FSM-01…13` | WP-01.3: `FSM-08`, `FSM-11…13`; WP-02.1: `FSM-01…05`, `FSM-07`, `FSM-10`; WP-02.2/02.3: `FSM-06`, `FSM-09` |
| Privacy `PRIV-01…10` | WP-04.1: `PRIV-10`; WP-04.2: `PRIV-01…05`, `PRIV-08…09`; WP-07.3: `PRIV-06…07` |
| Content `CONTENT-01…09` | WP-01.4: `CONTENT-07` identity; WP-03.1: `CONTENT-01…06`, `CONTENT-08…09` |
| Telemetry `TEL-01…15` | WP-07.1: `TEL-01…11`, `TEL-13`; WP-07.3: `TEL-12`; WP-07.2: `TEL-14…15` |
| Database/Redis `DB-01…20` | WP-01.1: `DB-01`; WP-01.2: `DB-09…10`, `DB-12…14`, `DB-18…19`; WP-01.3: `DB-02…04`; WP-01.4: `DB-05…07`, `DB-11`, `DB-15`; WP-03.4: `DB-08`; WP-04.2: `DB-16…17`; WP-09.2: `DB-20` |
| Delivery UX `UX-01…18` | WP-04.1: `UX-01`; WP-04.2: `UX-13` privacy truth; WP-04.3: `UX-12`, `UX-18` user-facing placement; WP-09.4: `UX-02`, `UX-04`, `UX-17`; WP-03.3: `UX-03`, `UX-15…16`; WP-03.4: `UX-05…07`; WP-05.3: `UX-08`; WP-08.1: `UX-09…10`; WP-05.2: `UX-11`; WP-07.4: `UX-14` |
| Security `SEC-01…10` | WP-00.4: `SEC-01…03`; WP-05.2: `SEC-05`; WP-05.3: `SEC-04`, `SEC-06`; WP-03.4: `SEC-07`; WP-08.2: `SEC-08…09`; WP-04.1: `SEC-10` |
| Legacy `LEG-01…04` | WP-02.1: `LEG-01…02`; WP-08.1: `LEG-03…04` |
| Company deployment `COMP-01…10` | WP-04.1: `COMP-01`, `COMP-04`, `COMP-06`, `COMP-08`; WP-04.2: `COMP-07` notice-version binding; WP-07.1: `COMP-02`; WP-10.1: `COMP-03`, `COMP-05`, `COMP-07` legal/company launch gate; WP-10.2: `COMP-09…10` |
| Operations `OPS-01…12` | WP-01.1: `OPS-02`, `OPS-07`; WP-09.1: `OPS-05`; WP-09.2: `OPS-03…04`, `OPS-09`; WP-09.3: `OPS-01`, `OPS-06`, `OPS-08`; WP-09.4: `OPS-10…11`; WP-03.3/03.4: preserve `OPS-12` |
| Exercise on demand `EOD-01…12` | Deferred B6 backlog. WP-06.1…06.3 retain the audit's required implementation order. |
| Miscellaneous `MISC-01…06` | WP-04.1: `MISC-01`; deferred: `MISC-02`; WP-08.3: `MISC-03…06` |

### Founder Decision implementation index

| Decision | Primary implementation owner |
|---|---|
| `FD-01…02` | WP-03.5 lifecycle completion and continuation |
| `FD-03…04` | WP-04.3 deterministic onboarding and internal slot tags |
| `FD-05` | WP-03.2 selection boundary; WP-03.4 optional feedback; WP-08.1 adaptation removal |
| `FD-06…07` | WP-03.3/03.4 presentation, callbacks, and feedback storage |
| `FD-08` | WP-01.3 and B2 lifecycle services |
| `FD-09` | WP-07.3 aggregation and B10 company gate |
| `FD-10` | WP-03.1 versioned Content Library |
| `FD-11` | B7 telemetry and interpretation ceiling |
| `FD-12` | WP-00.4, WP-01.1, and WP-09.3 recovery/release |
| `FD-13…14` | WP-03.3 and WP-04.3 user-facing product identity/preview |
| `FD-15` | WP-07.4 deterministic cycle summary |
| `FD-16` | WP-03.1/03.3 instructional GIF boundary; 2026-10-01 founder override requires only three instructional GIFs; six text-only records are valid |
| `FD-17` | WP-05.3 AI assistant admission and cost controls |
| `FD-18` | WP-04.1 access and WP-10.2 production deployment |
| `FD-19` | B6 independent on-demand channel, deferred outside MVP |

---

## 20. Progress tracker

### Program blocks

A package checkbox is marked only when the package is `VERIFIED`. A block
checkbox is marked only when every package nested under it is verified and the
block exit gate passes.

- [x] B0 — Development and infrastructure readiness
  - [x] WP-00.1 — Freeze the authentic starting baseline
  - [x] WP-00.2 — Establish the AI-assisted development workspace
  - [x] WP-00.3 — Make the local environment reproducible
  - [x] WP-00.4 — Secure configuration and Railway topology
- [x] B1 — Recovery, migration authority, and data foundations
  - [x] WP-01.1 — Restore, inspect, and establish Alembic authority
  - [x] WP-01.2 — Define the target schema and invariant ledger
  - [x] WP-01.3 — Implement the plan-centric lifecycle migration
  - [x] WP-01.4 — Establish event, privacy, and deployment primitives
- [x] B2 — Target lifecycle and runtime actions
  - [x] WP-02.1 — Remove dead lifecycle entrances and the schedule-adjustment tunnel
  - [x] WP-02.2 — Build the authoritative lifecycle service
  - [x] WP-02.3 — Complete runtime controls and plan-format behavior
- [x] B3 — Content, plan generation, presentation, and scheduled delivery
  - [x] WP-03.1 — Migrate the versioned Content Library
  - [x] WP-03.2 — Correct deterministic plan generation
  - [x] WP-03.3 — Introduce canonical ExercisePresentation and media delivery
  - [x] WP-03.4 — Make scheduled delivery and callbacks reconcilable
  - [x] WP-03.5 — Implement durable completion and automatic continuation
  - [x] WP-03.5 follow-up — Continue the plan independently of its summary
- [x] B4 — Access, privacy minimum, onboarding, and deterministic controls
  - [x] WP-04.1 — Implement deployment, entitlement, and enrollment authority
  - [x] WP-04.2 — Implement the minimum privacy and data-rights lifecycle
  - [x] WP-04.3 — Implement deterministic onboarding and user menu
- [x] WP-SCALE-01 annex — Repair verified bottlenecks in completed packages
- [x] B5 — AI assistant integration and bounded agency
  - [x] WP-05.1 — Build canonical AI assistant context and plan-aware tool exposure
  - [x] WP-05.2 — Implement the bounded tool-result loop
  - [x] WP-05.3 — Add failure, privacy, concurrency, and cost boundaries
  - [x] WP-05.4 — AI assistant acceptance and regression suite
- [ ] WP-SCALE-02 annex — Scheduled delivery and participant interaction capacity
- B6 — Independent exercise-on-demand channel. `DEFERRED` outside MVP.
  - WP-06.1–06.3 remain in the B6 backlog.
- [ ] B7 — Telemetry, aggregation, cycle summary, and founder reporting
  - [ ] WP-07.1 — Complete feature instrumentation and event reconciliation
  - [ ] WP-07.2 — Implement canonical metrics and restricted founder view
  - [ ] WP-07.3 — Complete independent aggregation and personal deletion
  - [ ] WP-07.4 — Replace the legacy report with deterministic cycle summary
- [ ] B8 — Legacy closure, security hardening, docs, and tooling
  - [ ] WP-08.1 — Complete legacy removal
  - [ ] WP-08.2 — Harden dependencies, container, configuration, and incident controls
  - [ ] WP-08.3 — Synchronize documentation, website, and development tools
- [ ] B9 — Full-system verification and isolated testnet release
  - [ ] WP-09.1 — Establish the canonical release test and CI baseline
  - [ ] WP-09.2 — Implement runtime supervision, health, and monitoring
  - [ ] WP-09.3 — Produce one reproducible release artifact and recovery contract
  - [ ] WP-09.4 — Run testnet acceptance, device QA, drills, and capacity tests
- [ ] B10 — Company production gate and controlled launch
  - [ ] WP-10.1 — Close legal, commercial, and deployment facts
  - [ ] WP-10.2 — Complete the per-deployment launch checklist
  - [ ] WP-10.3 — Execute the controlled production release
  - [ ] WP-10.4 — Monitor launch and close the deployment round

### Current package

| Field | Value |
|---|---|
| Last completed package | [WP-05.4 — AI assistant acceptance and regression suite](work_packages/WP-05.4_evidence.md#закриття-інтеграції), merged in [PR #283](https://github.com/baracuda3612/Love-Yourself-AI-Caring-Bot/pull/283) as `7b176a2`. B5 is `VERIFIED` for integration. |
| Next package | [WP-SCALE-02 — Scheduled delivery and participant interaction capacity](work_packages/WP-SCALE-02_annex.md). `READY` for baseline diagnosis. |
| Next action | Measure the current implementation, reproduce the stale-reply sequence and agree on repair scope with the founder. Close WP-SCALE-02 before starting WP-07.1. |
| Open release acceptance | Read [A43-01…06](work_packages/WP-04.3_acceptance_followups.md) when preparing WP-09.1, WP-09.3, WP-09.4, WP-10.1, WP-10.2 and WP-10.3. Carry each assigned scenario and its expected result and evidence into the owning WP plan. G1/G3/G4 and the applicable medical/device gates remain in force. |

### Private founder log

When useful, create or update
`love-yourself/session_log_YYYY-MM-DD.md` in the separate private `logs`
repository:

```text
Date and active package
Completed
Verification evidence
Decisions: context → decision → reason → consequence
Audit IDs moved and their new status
Open risks/blockers
Repository state and commits
Next exact action
```

This log is a founder convenience and private continuity record. It is not
required for GitHub code review, package verification, or merge. Everything a
reviewer needs must exist in the PR, work-package record, tests, or other
non-sensitive application-repository evidence.

The roadmap is updated only when package/block state, sequence, scope, or a
decision gate changes. Routine command output belongs in private notes or test
evidence, not in the roadmap.

---

## 21. Change-control rule

Roadmap changes fall into three classes:

1. **Clarification:** improves wording without changing product or sequence;
   edit in the applicable reviewable repository record. A copy in the private
   founder daily log is optional.
2. **Implementation discovery:** real code/data evidence changes a package's
   method or dependency; update the package and explain the evidence.
3. **Product/scope change:** changes an FD, privacy boundary, company output,
   beta hypothesis, or deferred feature; stop and obtain explicit founder
   approval before implementation.

No AI agent may silently convert an implementation convenience into product
behavior.

---

## 22. Historical first steps after roadmap approval

The sequence below was the initial handoff and has been completed through B3.
Use the current-package table above for the next step. This list records
historical startup work.

1. Complete WP-00.4 repository hardening and targeted verification.
2. Rotate compromised provider credentials with founder approval.
3. Run the founder-only testnet with explicitly disposable data during
   refactoring; defer paid backups and the verified scratch restore to Gate G1.
4. Confirm Gate G0.
5. Prepare `WP-01.1` against explicitly disposable testnet data; satisfy Gate
   G1 before company enrollment, market launch, or non-disposable migration.
6. Start application refactoring with a clean, reviewed, reversible package;
   do not begin with a broad rewrite.
