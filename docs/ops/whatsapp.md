# WhatsApp bills (Meta Cloud API)

Env in `deploy/.env.production` (backend and worker read it; never logged): `WA_TOKEN`, `WA_PHONE_NUMBER_ID`,
`WA_WABA_ID`, `WA_VERIFY_TOKEN` (any secret string you also type into Meta), `WA_APP_SECRET`.

1. In the backend container run `python manage.py whatsapp_submit_template`, then check approval with
   `python manage.py whatsapp_template_status` (template `ek_bill`, utility, English).
2. In Meta's app, set the webhook to `https://api.easykharcha.com/api/v1/whatsapp/webhook/`, the verify token to
   `WA_VERIFY_TOKEN`, and subscribe to `messages`. Posts without a valid `X-Hub-Signature-256` get 403.
3. Owner switches on Settings › Orders & Kitchen › "Send bills on WhatsApp automatically" (Growth/Pro, or
   Business › "Whatsapp override" in the admin). A bill with a customer phone is queued and sent by the worker.

Bills open at `https://app.easykharcha.com/bill/<token>` (public, read-only, noindex). Per invoice: `wa_status`
(queued, sent, delivered, read, failed), `wa_message_id`, `wa_error`. Usage counts in `BusinessUsage.whatsapp_bills_sent`.
