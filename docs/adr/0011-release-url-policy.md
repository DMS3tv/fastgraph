# 0011. The update feed may only point at this project

**Both ends of the update path are constrained.** The feed itself must be
fetched over TLS, and the release link it advertises must point at this
project's own GitHub organisation, checked again at the moment the URL is
handed to the operating system.

**Why.** The feed decides which URL the app hands to the user. A hijacked or
mistyped feed would otherwise steer users to an arbitrary download, and the
check has to happen at the point of use rather than only at parse time,
because the value that is used is not necessarily the value that was parsed.

**The check fails silently.** An update notice is a courtesy; it must never
break a launch or interrupt work.
