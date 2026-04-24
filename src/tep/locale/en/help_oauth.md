# OAuth2 Authentication

**Usage:** `tep oauth <provider> <email> <secret>`

**First run:** opens browser for authorization.
**Subsequent runs:** prints fresh access token to stdout.

## Arguments

- `provider` — email service (see list below)
- `email` — your email address
- `secret` — random string to encrypt stored tokens

## Providers

{providers}

## Usage in tep

Set as token command in account IMAP settings:

```
oauth2_token_cmd: "tep oauth gmail user@gmail.com mysecret"
```

When adding an account with OAuth2, the command is generated automatically.

## Token storage

Tokens are stored encrypted in `~/.config/tep/oauth2/`.
Each account has its own file, encrypted with the secret from the command.

## Adding new providers

Place a `.json` file in `src/tep/oauth2_providers/` directory.
See `README.md` in that directory for field descriptions.
