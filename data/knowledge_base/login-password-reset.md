# Password reset problems

## Reset email not arriving
1. Ask the customer to check spam and quarantine folders for mail from no-reply@example-app.com.
2. Reset links expire after 30 minutes; requesting a new link invalidates older ones, so only the newest email works.
3. Corporate mail filters sometimes block the sender. The customer's IT team should allowlist no-reply@example-app.com.

## Reset link says "invalid or expired"
This happens when the link was opened after 30 minutes, opened twice, or a newer reset was requested. Ask the customer to
request one new reset and open it within 30 minutes in the same browser.

## Accounts that use single sign-on
Users who sign in with SSO have no password in our system. They must reset their password with their identity provider
(Okta, Azure AD, Google Workspace), not with our reset form.
