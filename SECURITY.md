# Security notes

CampusFlow is an educational local-run project, not a hardened public service.
Before exposing an instance to a network:

- set a unique, random `CAMPUSFLOW_SECRET` value;
- disable Flask debug mode and use a production WSGI server;
- enable HTTPS and configure secure session-cookie attributes;
- add CSRF protection to every state-changing form;
- enforce password-reset and account-lockout policies;
- review role and record-level access rules for the institution's policy;
- back up and protect the SQLite database file.

The included demo credentials must never be used on a public installation.
