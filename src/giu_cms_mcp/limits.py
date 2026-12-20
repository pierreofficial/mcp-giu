"""Size limits shared by the web and worker processes (P04 R13)."""

# The default download limit (T029; `MAX_DOWNLOAD_BYTES` can change it for the web
# process). A ZIP whose inner files add up to more than this when unpacked is refused
# (T036).
MAX_FILE_BYTES = 100 * 1024 * 1024
