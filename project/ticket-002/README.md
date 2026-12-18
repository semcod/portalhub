# Ticket 002: Show the PersonAuth menu across PortalHub views

- **ID**: ticket-002
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-18

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION. Show the common PersonAuth menu in PortalHub's dashboard, boot and integration pages. Serve the same standard payload to API consumers and keep host discovery available through the existing local inventory route.

## Acceptance criteria

- [x] AC-01: The dashboard, boot and integration pages show the same PersonAuth entries and order.
- [x] AC-02: The standardized endpoint preserves the PersonAuth payload and the local inventory behavior passes existing tests.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
