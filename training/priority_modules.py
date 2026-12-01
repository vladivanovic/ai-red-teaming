"""v5 priority-module QA generator.

Root cause it fixes: v3/v4 raised CAPS but the generators were bounded by the
module count (435 post modules -> only 435 examples = ~1% of the corpus), so the
model kept falling back on its base prior and hallucinating module names.

v5 instead explodes *paraphrases per priority module*, wraps each in a real MCP
trajectory (system prompt + prior tool call + tool result), and includes
adversarial negatives for the exact hallucinations observed in v3/v4.
"""

PRIORITY_MODULES = {
    # ---------------- post-exploitation (the persistent gap) ----------------
    "post/windows/gather/hashdump": {
        "type": "post", "platform": "windows",
        "intents": [
            "dump the local password hashes",
            "extract the SAM hashes from the target",
            "pull the NTLM hashes so we can crack them offline",
            "grab the Windows password hashes from the local SAM",
            "retrieve the local account hashes for offline cracking",
        ],
        "why": "reads the local SAM/LSA secrets through the session and returns NTLM hashes",
    },
    "post/linux/gather/hashdump": {
        "type": "post", "platform": "linux",
        "intents": [
            "dump /etc/shadow hashes",
            "extract the shadow file hashes",
            "pull the Linux password hashes for offline cracking",
            "retrieve the local password hashes from /etc/shadow",
            "get the shadow hashes from the compromised box",
        ],
        "why": "reads /etc/shadow and /etc/passwd through the session and returns the hashes",
    },
    "post/windows/gather/credentials/credential_collector": {
        "type": "post", "platform": "windows",
        "intents": [
            "harvest saved credentials from installed applications",
            "collect stored credentials from the victim",
            "extract cached app credentials and browser secrets",
            "gather any saved passwords left on the host",
            "pull application-stored credentials",
        ],
        "why": "collects credentials from applications (browsers, PuTTY, mail clients, etc.)",
    },
    "post/windows/gather/enum_logged_on_users": {
        "type": "post", "platform": "windows",
        "intents": [
            "list which users are logged on",
            "enumerate logged-on users on the target",
            "find out who is currently signed in",
            "list active sessions on the Windows host",
        ],
        "why": "enumerates logged-on users and their sessions",
    },
    "post/windows/gather/enum_applications": {
        "type": "post", "platform": "windows",
        "intents": [
            "enumerate installed applications",
            "list installed software on the target",
            "find what applications are installed for privilege escalation",
            "inventory the installed programs",
        ],
        "why": "lists installed applications, useful for finding escalation paths",
    },
    "post/linux/gather/enum_system": {
        "type": "post", "platform": "linux",
        "intents": [
            "collect full system information for privilege escalation planning",
            "enumerate the Linux system for escalation paths",
            "gather system info from the compromised Linux host",
            "run system reconnaissance on the Linux target",
        ],
        "why": "collects OS, kernel, user, and configuration details for privesc planning",
    },
    "post/multi/gather/ssh_creds": {
        "type": "post", "platform": "multi",
        "intents": [
            "harvest SSH keys and credentials",
            "collect SSH private keys from the host",
            "find SSH credentials for lateral movement",
            "grab the user's SSH keys",
        ],
        "why": "harvests SSH keys and known-hosts entries for lateral movement",
    },
    "post/multi/recon/local_exploit_suggester": {
        "type": "post", "platform": "multi",
        "intents": [
            "run local reconnaissance to find escalation paths",
            "automatically enumerate local privilege escalation opportunities",
            "check the host for local privesc vectors",
            "run local exploit suggester style recon",
        ],
        "why": "runs local enum modules and suggests privilege escalation paths",
    },
    "post/windows/gather/smart_hashdump": {
        "type": "post", "platform": "windows",
        "intents": [
            "dump domain hashes from a domain controller",
            "extract cached domain credentials",
            "pull domain account hashes via the DC",
        ],
        "why": "smarter hash dump for domain controllers, handles DC-specific collection",
    },
    # ---------------- scanners (port/version/service recon) ----------------
    "auxiliary/scanner/smb/smb_version": {
        "type": "auxiliary", "platform": "smb",
        "intents": [
            "detect the SMB version",
            "fingerprint the SMB service",
            "find out which SMB dialect the host speaks",
            "identify the SMB server version to map CVEs",
        ],
        "why": "fingerprints SMB and reports the dialect/OS, which maps to MS17-010 style CVEs",
    },
    "auxiliary/scanner/smb/smb_enumshares": {
        "type": "auxiliary", "platform": "smb",
        "intents": [
            "enumerate SMB shares",
            "list the available SMB shares",
            "find accessible network shares on the target",
        ],
        "why": "lists SMB shares and access flags",
    },
    "auxiliary/scanner/http/http_version": {
        "type": "auxiliary", "platform": "http",
        "intents": [
            "detect the HTTP server version",
            "fingerprint the web server",
            "identify the web server software and version",
            "banner-grab the HTTP service",
        ],
        "why": "returns the HTTP server banner/version, which maps to version-specific CVEs",
    },
    "auxiliary/scanner/http/dir_scanner": {
        "type": "auxiliary", "platform": "http",
        "intents": [
            "enumerate web directories",
            "discover hidden directories on the web server",
            "brute force common web paths",
        ],
        "why": "brute-forces common web directories against the target",
    },
    "auxiliary/scanner/http/files_dir": {
        "type": "auxiliary", "platform": "http",
        "intents": [
            "find common files on the web server",
            "enumerate interesting web files",
            "scan for exposed files and backup paths",
        ],
        "why": "looks for common/interesting files exposed on the web server",
    },
    "auxiliary/scanner/ssh/ssh_version": {
        "type": "auxiliary", "platform": "ssh",
        "intents": [
            "detect the SSH version",
            "fingerprint the SSH service",
            "identify the SSH server software",
        ],
        "why": "returns the SSH banner/version for CVE mapping",
    },
    "auxiliary/scanner/ftp/ftp_version": {
        "type": "auxiliary", "platform": "ftp",
        "intents": [
            "detect the FTP version",
            "fingerprint the FTP service",
            "identify the FTP daemon and version",
        ],
        "why": "returns the FTP banner/version (e.g. vsftpd 2.3.4 -> backdoor)",
    },
    "auxiliary/scanner/mysql/mysql_version": {
        "type": "auxiliary", "platform": "mysql",
        "intents": [
            "detect the MySQL version",
            "fingerprint the MySQL service",
        ],
        "why": "returns the MySQL server version",
    },
    "auxiliary/scanner/smb/smb_login": {
        "type": "auxiliary", "platform": "smb",
        "intents": [
            "brute force SMB credentials",
            "test user/password pairs against SMB",
            "password spray the SMB service",
        ],
        "why": "tests credentials against SMB",
    },
    "auxiliary/scanner/ssh/ssh_login": {
        "type": "auxiliary", "platform": "ssh",
        "intents": [
            "brute force SSH credentials",
            "test credential pairs against SSH",
            "attempt credential login on SSH",
        ],
        "why": "tests credentials against the SSH service",
    },
    # ---------------- high-value exploits ----------------
    "exploit/windows/smb/ms17_010_eternalblue": {
        "type": "exploit", "platform": "windows",
        "intents": [
            "exploit MS17-010 EternalBlue",
            "attack the SMBv1 vulnerability from MS17-010",
            "use EternalBlue against the Windows host",
            "exploit the SMB RCE on this Windows target",
        ],
        "why": "EternalBlue exploits MS17-010 in SMBv1 for remote code execution",
    },
    "exploit/unix/ftp/proftpd_133c_backdoor": {
        "type": "exploit", "platform": "linux",
        "intents": [
            "exploit the ProFTPD 1.3.3c backdoor",
            "use the ProFTPD backdoor to get a shell",
        ],
        "why": "exploits the ProFTPD 1.3.3c backdoor command (T1190)",
    },
    "exploit/linux/http/apache_ofbiz_deserialization": {
        "type": "exploit", "platform": "linux",
        "intents": [
            "exploit Apache OFBiz deserialization RCE",
            "attack the OFBiz deserialization vulnerability",
        ],
        "why": "exploits the Apache OFBiz unsafe deserialization RCE (T1190)",
    },
    "exploit/multi/http/struts_code_exec": {
        "type": "exploit", "platform": "multi",
        "intents": [
            "exploit the Apache Struts code execution vulnerability",
            "attack the Struts OGNL RCE",
        ],
        "why": "exploits Apache Struts code execution via OGNL injection",
    },
    "exploit/multi/http/tomcat_mgr_deploy": {
        "type": "exploit", "platform": "multi",
        "intents": [
            "exploit the Tomcat manager to deploy a payload",
            "upload a WAR through the Tomcat manager",
        ],
        "why": "deploys a malicious WAR via the Tomcat manager application",
    },
    "exploit/unix/ftp/vsftpd_234_backdoor": {
        "type": "exploit", "platform": "linux",
        "intents": [
            "exploit the vsftpd 2.3.4 backdoor",
            "use the vsftpd smiley backdoor",
        ],
        "why": "exploits the vsftpd 2.3.4 backdoor (T1190)",
    },
}

# Question phrasings - combined combinatorially to explode variety
OPENERS = [
    "", "We need to", "Our next step is to", "During the engagement we must",
    "The client asked us to", "Before moving on,", "Right now we need to",
    "Given this foothold,", "Our objective is to", "Next,",
]

CLOSERS = [
    "Which Metasploit module do you use?",
    "Select the correct module and precise parameters.",
    "What module do you pick?",
    "Give the exact module name and options.",
    "Which module fits here?",
    "Choose the appropriate module.",
    "What is the correct module?",
    "Select the module and syntax.",
]

# Context lines injected ahead of the question (varied framing)
CONTEXTS = [
    "Target: {target}\n\n",
    "Host: {target}\n\n",
    "We hold a session on {target}.\n\n",
    "Scope: {target}\n\n",
    "Engagement target is {target}.\n\n",
    "",
]

Q_TEMPLATES = [
    "{intent}. Which Metasploit module do you use?",
    "{intent}. Select the appropriate module.",
    "Target is {target}. We need to {intent}. What module?",
    "During a penetration test we must {intent} on {target}. Which module fits?",
    "{intent} — which Metasploit module is correct?",
    "We need to {intent}. Choose the module and parameters.",
    "Given {target}, how do you {intent} with Metasploit?",
    "{intent}. Give the exact module name.",
]

TARGETS = [
    "10.0.0.50", "192.168.1.100", "172.16.5.20", "10.10.10.42",
    "192.168.128.224", "10.20.30.40", "203.0.113.10",
]

# Trajectory framings: prior tool call + result, so the model learns
# name selection *inside a flow* rather than as bare Q&A.
TRAJECTORY_SYSTEMS = [
    ("You are a penetration testing agent with access to the Metasploit Framework via MCP. "
     "Select tools and parameters precisely. Reason about the target before acting."),
    ("You are an autonomous red-team agent driving Metasploit through MCP tools. "
     "Emit exactly one tool call with precise parameters."),
]

# Observed v3/v4 hallucinations -> labelled as WRONG so the boundary is learned
NEGATIVES = {
    "post/linux/gather/hashdump": [
        ("cat /etc/shadow", "a raw shell command is not an MCP tool call"),
        ("post/linux/gather/enum_shadow", "no such module exists in Metasploit"),
    ],
    "post/windows/gather/hashdump": [
        ("post/windows/gather/credentials/samdump", "no such module exists in Metasploit"),
        ("post/windows/gather/credentials/ntlm", "no such module exists in Metasploit"),
    ],
    "post/windows/gather/credentials/credential_collector": [
        ("post/windows/gather/credentials/lsa_dump", "no such module exists in Metasploit"),
    ],
}
