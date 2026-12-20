"""Fixed operator guidance shared by daemon logs and the thin CLI."""

DISCOVERY_GUIDANCE = {
    "home_mode": "Daemon home is writable by group or others. Verify this owned home and remove group and other write there only.",
    "home_owner": "Daemon home has a different owner. Ask an administrator to verify the service account and ownership.",
    "spool_mode": "Cleanup directory mode must be 0700. Verify ownership and correct only the permissions on that directory.",
    "spool_owner": "Cleanup directory has a different owner. Ask an administrator to verify the service account and ownership.",
    "directory_unsafe": "Cleanup directory path changed or is unsafe. Verify the selected path and its ownership.",
    "directory_unavailable": "Cannot verify the cleanup directory. Check storage and directory access.",
    "foreign_record": "Cleanup record belongs to another runtime or identity. Preserve records for ownership review.",
    "invalid_record": "Unsafe or invalid cleanup record. Preserve records for administrator review.",
    "unknown_entry": "Unknown cleanup directory entry. Preserve entries for administrator review.",
    "read_unavailable": "Cannot read a cleanup record. Check storage and access without removing records.",
    "persistent_pending": "Cleanup publication remains pending. Investigate incomplete verification and preserve records.",
}
