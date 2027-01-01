# KCB Buni integration — deployment checklist

This integration is intentionally not production-ready until KCB confirms the missing contract details below.

## Implemented in ElimuSuite

- KCB OAuth client-credentials support using the documented UAT token URL.
- STK Push request construction using the documented field names.
- Parent fee portal KCB payment option.
- STK callback correlation using CheckoutRequestID, with MerchantRequestID and customer-phone consistency checks when supplied.
- Successful callback amount and bank-receipt validation.
- Idempotent bank receipt storage and existing school finance posting path.
- KCB IPN payload mapping and the documented acknowledgement shape.
- Tenant-scoped channel lookup and callback processing.

## Required from KCB before production

1. The approved UAT and production STK Push request URLs.
2. Confirmation of the production OAuth token URL and production consumer credentials.
3. The official IPN Signature verification contract: algorithm, exact signed bytes/canonicalisation, encoding, and public key/certificate or secret provisioning and rotation process.
4. Confirmation whether the STK callback is authenticated/signed, and the required verification method.
5. Confirmation of the meaning and provisioning of sharedShortCode, orgShortCode and orgPassKey for each school.
6. UAT test merchant/paybill configuration and sample successful and failed STK/IPN notifications.
7. IPN retry policy, timeout, and exact HTTP/JSON acknowledgement requirements.

The supplied IPN specification shows a Signature header but does not define how to verify it. Do not replace that missing contract with an assumed HMAC implementation. The current IPN handler requires a separately configured X-IPN-Secret for KCB; enable it only if KCB explicitly confirms that mechanism. The STK callback URL token is a routing secret, not proof of callback authenticity.

## Render environment settings

Configure only after KCB supplies and approves the values:

- `KCB_STK_URL`: approved STK request endpoint.
- `KCB_TOKEN_URL`: approved production OAuth token endpoint (production only).
- `KCB_UAT_TOKEN_URL`: optional override; default is the UAT token URL in KCB's STK document.

Store each school's consumer key, consumer secret, and any organisation pass key in the encrypted KCB bank-channel settings, not in source code or GitHub. Never commit credentials or sample Authorization headers from the PDF.

## UAT acceptance tests

- Token acquisition succeeds with the school's own UAT credentials.
- Valid STK request reaches the approved KCB endpoint.
- Accepted STK request remains PENDING until a callback arrives.
- Successful callback creates exactly one bank transaction and, where configured and eligible, exactly one school receipt and ledger posting.
- Failed/cancelled/timed-out callbacks do not create receipts.
- Duplicate callbacks do not create duplicate transactions or receipts.
- Wrong checkout ID, mismatched merchant ID, mismatched phone, mismatched amount, missing receipt reference, malformed payload, and unauthenticated callback are rejected or quarantined.
- IPN signature verification is validated against KCB's official test vectors.
- IPN duplicate delivery is idempotent; malformed or invalid notifications receive a non-success acknowledgement.
- Verify tenant isolation across two test schools.
- Confirm unmatched transactions and cases with no active term are visible to finance staff for reconciliation.

## Release gate

Do not merge this branch into main or deploy it to the live Render service until all required KCB details are received, signature/authentication is implemented and tested, the full UAT acceptance list passes, and the school finance team approves the reconciliation process.
