"""Size limits shared by the web and worker processes (P04 R13)."""

# A download over this size is refused (T029). A ZIP whose inner files add up to more
# than this when unpacked is refused too (T036).
MAX_FILE_BYTES = 100 * 1024 * 1024
