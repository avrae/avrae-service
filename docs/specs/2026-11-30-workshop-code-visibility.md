# Spec: Restrict Workshop alias/snippet code to collection owners and editors

- **Date:** 2026-11-30
- **Owning team:** Platform/DDBIPE
- **Drafted by:** Daniel Agudelo
- **Status:** Implemented
- **Linked Jira:** DDBIPE-1551
- **Linked ADR(s):** N/A

## Context

`GET /workshop/collection/<id>/full` returns every alias and snippet's `code` to any caller, logged in or not, for
UNLISTED and PUBLISHED collections. `GET /workshop/alias/<id>` and `GET /workshop/snippet/<id>` have no auth and no
private check, so they return the active code and the full version history even for PRIVATE collections. Neither the
dashboard nor the bot shows Workshop code to non-editors, so the API was the only place it leaked.

## Goal

Only a collection's owner and editors receive `code` and code versions from the Workshop API, in every publish state.
PRIVATE collections' aliases and snippets return 403 to everyone else.

## Non-goals

- Does not change any other Workshop route; the `/code` and write routes already require owner or editor permissions.
- Does not change avrae.io or the bot. avrae.io's public view never reads `code`, its edit screens send `Authorization`,
  and the bot reads Workshop data from MongoDB directly.

## Constraints

- **Coexistence:** response shape stays the same for owners and editors. For everyone else `code` is left out and
  `versions` is `[]`.
- **Compliance / cost / deadline:** N/A

## Plan

1. `WorkshopCollectableObject.to_dict` takes `include_code` (default `True`, so MongoDB writes are unchanged). When it is
   false, `code` is left out and `versions` is empty.
2. A `check_can_view(coll, user)` helper raises 403 for private collections the user can't edit, and returns whether they
   can edit.
3. `/collection/<id>/full`, `/alias/<id>` and `/snippet/<id>` use `@maybe_auth` and `check_can_view`, and pass its result
   as `include_code`.

## Verification

- **Tests:** `tests/workshop_code_visibility_test.py` covers anonymous, non-editor, editor and owner callers for each
  endpoint in PRIVATE, UNLISTED and PUBLISHED, plus the existing `/code` routes. Run with
  `MONGO_URL=... REDIS_URL=... pytest tests/`. Against unpatched code, 16 of 38 fail (the leak cases).
- **Smoke test (local):** avrae.io dev server against the patched service: the public collection page as a
  non-editor, plus the edit page, the code-version view and setting the active version as owner and as editor.
- **Live (after deploy):** without `Authorization`, `/full`, `/alias/<id>` and `/snippet/<id>` on a published collection
  return no `code`, and an alias in a private collection returns 403. With the owner's token, code is still returned.

## Risks

- **Third-party tools that read other users' code break.** This is intended. The change is announced in `#contrib`.
  Tools that send the user's own session token keep working for that user's collections.

## Rollback plan

Revert the PR. The change is stateless and touches no stored data.

## Open questions

None.
