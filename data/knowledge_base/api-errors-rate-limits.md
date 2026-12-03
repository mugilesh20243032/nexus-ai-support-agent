# API errors and rate limits

## HTTP 429 Too Many Requests
The public API allows 100 requests per minute per API key. Responses include the headers X-RateLimit-Remaining and
Retry-After. Clients should wait for Retry-After seconds and use exponential backoff.

## HTTP 401 Unauthorized
The API key is missing, revoked or sent in the wrong header. Keys must be sent as "Authorization: Bearer <key>". Revoked
keys cannot be restored; create a new key under Settings → API keys.

## HTTP 5xx errors
Occasional 502/503 responses during deployments are retried safely by idempotent requests. Repeated 5xx errors for many
minutes may indicate an outage: check the status page and escalate to engineering with request IDs.
