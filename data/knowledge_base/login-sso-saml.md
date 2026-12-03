# Single sign-on (SAML) errors

## "SAML response signature invalid"
The identity provider is signing with a certificate that does not match the one uploaded in Admin → Security → SSO. This
usually happens after the IdP rotates its certificate. The admin should download the new certificate from the IdP and upload
it in the SSO settings.

## Users are redirected back to the login page
Check that the user's email domain is listed under "Verified domains" and that the IdP sends the email address as the NameID.
Users whose domain is not verified cannot use SSO.

## Locked out after enabling "Require SSO"
Workspace owners can always sign in with the emergency owner link sent to their email address, even when SSO is required.
