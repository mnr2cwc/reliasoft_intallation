# XFMEA 2023 connector development plan

The goal is to synchronize an MBSE model with XFMEA repeatedly, preserve the system hierarchy and keep engineers' edits intact. A second import of an unchanged model should produce zero changes.

## Starting point

The [current Python API](README.md) uses one persistent Windows connection. It reads items, functions, failure modes, effects and causes. It can create top-level and nested items, add analysis records and edit selected fields. In-place sessions support explicit commit, verification and rollback of pending changes.

Phases 1–3 are implemented for the sample with Windows acceptance pending. Phase 4 is deferred. Phase 5 is a proposal for the calling application. The [typed Python API](API.md) is available alongside the original dictionary API. Start with closed, offline Standard FMEA test files using the effects-before-causes structure. Keep the Windows path usable from 64-bit Python without extra pip packages.

## Phase 1 — Build and navigate the hierarchy

- [x] List accessible projects by name and ID and show which support editing.
- [x] Create an item under an existing item. Preserve sibling order and reject missing parents or parents in another project.
- [x] Retrieve parents, children, ancestors and descendants. Distinguish child items from functions on the same item.
- [x] Search by record type, name, part number, description and rating. Report ambiguous matches when a caller expects one result.

**Windows acceptance pending** — Run [the hierarchy verification script](verify_hierarchy.py) and check the [Windows instructions](README.md#build-and-inspect-a-hierarchy).

**Acceptance test** — Create Vehicle → Cooling System → Coolant Pump and a sibling pump. Attach an FMEA to one pump. Commit, reopen in XFMEA and verify the order, parent IDs and analysis. Repeat with rollback and verify that nothing was added.

## Phase 2 — Match records by configurable keys

- [x] List supported key fields for each type, including user text fields.
- [x] Support single and composite keys, per-type defaults and per-call overrides.
- [x] Match exactly within one project and record type, optionally within a parent or at the root.
- [x] Create missing records, update selected fields and skip unchanged records.
- [x] Change keys explicitly while preserving record IDs. Reject incomplete keys, ambiguous matches and collisions.
- [x] Extend the tester and exercise repeat imports, commit, rollback and independent read-back.

**Windows acceptance pending** — Run [verify_keys.py](verify_keys.py) on the original closed sample. Follow the [key guide](README.md#match-records-by-configurable-keys) to check the renamed pump, its FMEA and saved engineering fields. Reopen the copy after checking it in XFMEA.

### Optional MBSE UUID

A UUID can still serve as a key. If models share a project, include a stable source identifier in the key when needed. Confirm field usage before storing identifiers.

The sample `RSDatabase1.rsr23` contains `UT1` through `UT5` on all five record tables. In project 1, `fmInterfaceProperty` marks the first user text property as hidden for each of those record types. Hidden fields may already hold data.

For a visible ID, use **Project → Management → Configurable Settings → Interface Style** in XFMEA 2023. Select the record type, enable a spare property such as **Item User Text 1**, and set its **Display Name** to **MBSE UUID**. The intended result is a labeled property on the item. Check worksheet placement and report output separately. A new SQL column alone has no documented path into the XFMEA interface.

Before choosing a storage field, enter a known value in XFMEA and confirm which database column changes for each record type. If the ID should stay out of the interface, evaluate a separate mapping file keyed by database, project, record type and record ID. Plan how that file travels with database copies.

See [XFMEA 2023 Interface Styles](https://help.reliasoft.com/xfmea_rcm23/content/interface_styles.htm) and the bundled [Customizing Record Properties](../ReliaSoft%202023/Help/XFMEA_RCM23/content/interface_style_window.htm).

## Phase 3 — Move, reorder and remove records

- [x] Move records between valid parents and reorder siblings. Reject cycles, unsupported links and cross-project moves.
- [x] Preview dependencies before deletion. Block removal if references would break. Flag records missing from an import for review and require an explicit deletion request.

**Windows acceptance pending** — Run [verify_structure.py](verify_structure.py) and follow the [move and deletion checks](README.md#move-reorder-and-remove-records). Deletion is limited to unreferenced leaves.

**Acceptance test** — Move the pump with its analysis intact, verify the old and new branches, and test rollback. Confirm that an attempted deletion with unresolved dependencies leaves the project unchanged.

## Phase 4 — Expand XFMEA coverage (deferred)

- [ ] Add prevention and detection controls, recommended actions, owners, due dates and completion status.
- [ ] Investigate requirement associations, attachments, record metadata, grouped effects, linked analyses and additional profiles.
- [ ] Compare initial and revised risk values with XFMEA for each supported profile. Verify recalculation behavior before enabling writes that depend on it.

**Acceptance test** — Compare records created in XFMEA with connector-created equivalents after reopening. Verify relationships, displayed values and risk calculations. Keep unverified structures read-only or reject them.

## Phase 5 — Synchronize in batches

- [ ] Compare the MBSE export and XFMEA project against the last successful sync. Define which fields each system owns and flag conflicting edits for review.
- [ ] Preview creates, edits, moves, removals and conflicts. Apply approved changes in a transaction using the persistent connection.
- [ ] Save a change log and advance the synchronization baseline only after verifying the commit. Measure read, write and verification times on representative projects.

**Acceptance test** — Modify the same field in both systems and confirm that the conflict is reported before writing. Simulate a failed batch, verify rollback, then rerun an unchanged successful import and confirm zero writes.

## Safeguards throughout development

- Offer an optional backup before opening a file for in-place changes. Keep the selected file as the edit target.
- Add a dry run, before-and-after values, integrity checks and optional SQL diagnostics that omit sensitive values.
- Test each write with commit, reopen, rollback and invalid inputs. Check permissions, locks, IDs and relationships. If the outcome of a commit is unknown, inspect the file before retrying.
- Extend the [interactive tester](xfmea_tester.py) and automated tests as each feature becomes available. Record verified field mappings and limitations in [XFMEA notes](XFMEA_NOTES.md).
