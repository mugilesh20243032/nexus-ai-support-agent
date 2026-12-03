# Printing or another OS service stopped

## Symptoms
Printing fails with "spooler not running", audio disappears, or another built-in feature stops. The diagnostics show the matching OS service as stopped (for example Spooler for printing).

## Fix
Restart the stopped service. Only allowlisted services may be restarted. This is a moderate-risk change (R2) and needs approval. Verify the service is running afterwards.

## Escalate when
The service stops again within minutes: a desktop support engineer checks the logs and drivers.
