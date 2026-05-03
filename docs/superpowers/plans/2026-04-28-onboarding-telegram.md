# Onboarding guide Telegram — Implementation Plan

> **Status: Implementation complete. Remaining items listed below.**

**Goal:** Build the complete onboarding flow: `/start` → Stripe Checkout → Railway one-click deploy → proxy ping → first vocal prompt.

**140 tests passing. 7 commits on main.**

---

## Completed Tasks

- [x] **Task 1:** Add `onboarding_step` to Tenant model (#41) — `9b52071`
- [x] **Task 2:** Rewrite `/start` to route by onboarding state (#41) — `e7cfbb2`
- [x] **Task 3:** Post-payment onboarding messages + token generation (#42) — `8fda97a`
- [x] **Task 4:** Detect proxy connection + "Connecte !" message (#43) — `95bdfea`
- [x] **Task 5:** 1h reminder for incomplete setup (#44) — `faf7d3a`
- [x] **Task 6:** Gate handlers for non-active tenants (#44) — `39f3f80`
- [x] **Review fixes:** Voice gate ordering, URL encoding, cleanup — `b967fb3`

---

## Remaining Items (from final code review)

### Important — should do before shipping

- [ ] **Wire `send_onboarding_messages` into the Stripe webhook**
  - `send_onboarding_messages` in `src/telegram/onboarding.py` is implemented and tested but never called from production code
  - After Stripe checkout, the user gets no Telegram notification unless they tap `/start` again
  - Fix: call `send_onboarding_messages` from `_handle_checkout_completed` in `src/billing/webhooks.py` (needs bot reference — same pattern as `_schedule_onboarding_reminder`)

- [ ] **Add test for `handle_voice` gate**
  - `handle_voice` is gated but there's no test for it
  - Add `test_handle_voice_blocked_for_paid_user` in `tests/test_onboarding.py` (same pattern as `test_handle_message_blocked_for_paid_user`)

- [ ] **Create Alembic migration for `onboarding_step` column**
  - Column has `server_default="new"` but no migration file exists
  - Run: `alembic revision --autogenerate -m "add onboarding_step to tenants"`
  - Verify migration backfills existing rows with `"new"`

### Nice to have — can defer

- [ ] **Combine WebSocket DB sessions** — `src/websocket/server.py` uses 3 separate `get_db()` calls for token validation, marking connected, and activation. Could merge "mark connected" + "activate" into one session for atomicity.

- [ ] **Add state transition validation** — no enforcement that `onboarding_step` follows `new → payment_pending → paid → active`. Any code path can set it to anything. Consider a helper method on Tenant.

---

## Architecture Reference

```
/start (new) → Stripe Checkout link
  ↓
Stripe webhook → onboarding_step=paid, ProxyConnection created, 1h reminder scheduled
  ↓
User deploys Railway (one-click, SHARED_TOKEN + CENTRAL_WS_URL pre-filled)
  ↓
Proxy connects WebSocket → onboarding_step=active → "Connecte !"
  ↓
User sends first vocal → agent processes normally
```

**State machine:** `new` → `payment_pending` → `paid` → `active`

**Files modified:**
- `src/models/tenant.py` — `onboarding_step` field
- `src/telegram/handlers.py` — `/start` routing + gate
- `src/telegram/onboarding.py` — new (messages, activation, reminder)
- `src/billing/webhooks.py` — ProxyConnection + onboarding
- `src/websocket/server.py` — activation + `secrets.compare_digest`
- `src/config.py` — `railway_template_url`
