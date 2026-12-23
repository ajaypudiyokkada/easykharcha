# Plans and billing (no payment gateway)

Only **Growth** and **Pro** exist. Every signup starts a 3-month Growth trial (`billing_status=trial`, pending payment).
Sales collects payment; an admin records it.

States: trial / pending_payment -> (end date passes) grace, 7 days, everything works with a red banner -> read_only
(sign in and read everything, every write refused with a 402). paid -> (`paid_until` passes) grace -> read_only.
Nothing is deleted. The daily worker (and every request) moves businesses along (`businesses/billing.py`).

Django admin > Businesses: filter "Pending payment" (trial, pending or grace, with trial end and days left);
actions "Mark as paid" (plan, paid until, note) and "Extend trial by 7 days".

Email to sales@easykharcha.com on every new signup and when a business enters grace. Queued in `OutboxEmail` and sent by
the worker; with no email server it is only logged. Env (add to `deploy/.env.production`, all optional):

    EMAIL_HOST=
    EMAIL_PORT=587
    EMAIL_HOST_USER=
    EMAIL_HOST_PASSWORD=
    EMAIL_USE_TLS=True
    DEFAULT_FROM_EMAIL=EasyKharcha <noreply@easykharcha.com>
    ADMIN_BASE_URL=https://api.easykharcha.com   # for the admin link in the email
