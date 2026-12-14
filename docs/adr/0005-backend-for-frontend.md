# ADR 5: The browser talks only to the web server

**Status:** accepted, December 2026

## Context

The API expects an access token in a header. A browser app has to keep that token somewhere. The
token cannot be withdrawn before it expires, so a stolen one is a real problem.

## Decision

The Next.js server is a backend for the frontend. It exchanges email and password for the token
and stores it in an `httpOnly`, `SameSite=Lax` cookie. Requests of the browser go to the same paths
on the web server, which adds the token and streams request and response through.

## Alternatives

- **Token in `localStorage`, API called directly:** less code, but any script injected into a page
  can read the token and use it elsewhere. Also needs CORS.
- **Session cookies in the API:** works for browsers, but scripts and the benchmark runner would
  need a second way to sign in.

## Consequences

- Cookies are sent automatically, so requests of other websites must be refused: `SameSite`, and a
  check of `Sec-Fetch-Site` on every request that changes something.
- The API sees one address for all users. The web server passes on the real one together with a
  shared secret; the API ignores the header without it.
- In production a reverse proxy has to stand in front of the web server and append the real address
  to `X-Forwarded-For`. Without one, a client can make up its address and avoid the limit per
  address. The limit per account still holds.
- A file above the size limit is refused before the browser has sent it, and the browser does not
  notice. The web app therefore checks the size itself.
