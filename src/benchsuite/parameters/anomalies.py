"""Parameters of pcstate.anomalies: what makes a process worth a look.

Sources: MITRE ATT&CK techniques named below (attack.mitre.org); Microsoft Learn for the normal
location of Windows processes. The weights are a maintainer decision (2026-12-13): a strong
signal has few innocent explanations, a medium one has some, a weak one has many.
"""

# Windows processes and the folders (below %SystemRoot%, "" = itself) they really run from.
# T1036.005 "Masquerading: Match Legitimate Name or Location".
WINDOWS_PROCESS_HOMES = {
    "svchost.exe": ("system32", "syswow64"),
    "lsass.exe": ("system32",),
    "csrss.exe": ("system32",),
    "smss.exe": ("system32",),
    "wininit.exe": ("system32",),
    "winlogon.exe": ("system32",),
    "services.exe": ("system32",),
    "spoolsv.exe": ("system32",),
    "taskhostw.exe": ("system32",),
    "dllhost.exe": ("system32", "syswow64"),
    "conhost.exe": ("system32",),
    "rundll32.exe": ("system32", "syswow64"),
    "runtimebroker.exe": ("system32",),
    "explorer.exe": ("", "syswow64"),
    "dwm.exe": ("system32",),
    "fontdrvhost.exe": ("system32",),
    "sihost.exe": ("system32",),
    "ctfmon.exe": ("system32",),
    "searchindexer.exe": ("system32", "syswow64"),
}
# Shortest name compared for look-alikes (one letter away): shorter ones collide by chance.
LOOKALIKE_MIN_CHARS = 10

# Folders programs are not normally run from (lower case, as path fragments). T1204, T1036.
UNUSUAL_WINDOWS_DIRS = ("\\appdata\\local\\temp\\", "\\windows\\temp\\", "\\$recycle.bin\\",
                        "\\users\\public\\", "\\downloads\\", "\\perflogs\\")  # fmt: skip
UNUSUAL_UNIX_DIRS = ("/tmp/", "/var/tmp/", "/dev/shm/")

# A document-like extension before the real one (invoice.pdf.exe). T1036.007.
DOUBLE_EXTENSION = r"\.(pdf|docx?|xlsx?|pptx?|jpe?g|png|txt|zip|mp[34])\.(exe|scr|com|pif|bat|cmd)$"

# Command-line patterns: name -> (regular expression, weight). Only the name is ever reported:
# command lines can hold passwords.
COMMAND_PATTERNS = {
    "coin_miner": (r"stratum\+(tcp|ssl)://|--donate-level|\bxmrig\b", "strong"),  # T1496
    "script_from_web": (r"\bmshta(\.exe)?\W+https?:|/i:https?:\S+\s+scrobj", "strong"),  # T1218
    "download_and_run": (
        r"\b(iex|invoke-expression)\b.*(downloadstring|invoke-webrequest|\biwr\b)",
        "strong",
    ),  # T1059.001
    "encoded_command": (r"\s-e(nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{40,}", "medium"),  # T1027
}

# Document and mail programs that should not start a command interpreter. T1566, T1059.
DOCUMENT_PROGRAMS = ("winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe", "acrord32.exe",
                     "acrobat.exe", "onenote.exe")  # fmt: skip
INTERPRETERS = ("powershell.exe", "pwsh.exe", "cmd.exe", "wscript.exe", "cscript.exe", "mshta.exe",
                "rundll32.exe", "regsvr32.exe")  # fmt: skip

# CPU share of the whole machine that makes an unsigned program worth a look. T1496.
UNSIGNED_BUSY_CPU_PCT = 10.0
CPU_SAMPLE_S = {"quick": 3.0, "standard": 10.0, "deep": 30.0}

# Sites whose redirection in the hosts file blocks updates or protection. T1562, T1565.001.
PROTECTED_HOSTS = ("microsoft.com", "windowsupdate.com", "bitdefender.", "kaspersky.", "eset.",
                   "avast.", "avg.com", "norton.", "mcafee.", "malwarebytes.", "sophos.",
                   "virustotal.com")  # fmt: skip

TAMPER_TIMEOUT_S = 90.0
MAX_LISTED = 25
