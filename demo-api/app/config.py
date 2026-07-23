# --- VULN: API2:2023 Broken Authentication --------------------------------
# This looks like a leftover dev value that never got rotated for
# "production." It's weak, guessable, and hardcoded directly in source
# rather than pulled from a secrets manager. On its own that's already bad
# practice; combined with the verbose error handler in main.py (which
# accidentally dumps this value in a 500 response), it's fully exploitable.
JWT_SECRET_KEY = "changeme-2019"
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = 60
