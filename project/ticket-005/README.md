# Ticket 005: Separate PortalHub web navigation from the host inventory

- **ID**: ticket-005
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-18

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION. Use the same-origin PersonAuth menu in PortalHub views. Describe the public catalogue and host inventory as separate API contracts and migrate the integrations view to the host inventory.

## Acceptance criteria

- [ ] AC-01: The integrations view loads the host inventory through the canonical route, the shared header loads the PersonAuth catalogue and legacy responses stay compatible.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
