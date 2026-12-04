"""
Security batch 27 (4 Dec 2026): this repository is public on GitHub and carried
`cookies.txt.bak`, a full browser cookie export (Google, GitHub, Cloudflare,
PayPal, Airwallex, LINE Business, Facebook, Microsoft, OpenAI ...), plus real
PINECONE_API_KEY / OPENCLAW_API_KEY values in README.md.

This test reads every git-tracked file and fails if any of them looks like a
cookie export or carries a live-looking key. It needs git, nothing else:

    python -m unittest tests.test_no_leaked_secrets -v

Point it at another tree (positive control on an old checkout):

    LEAK_SCAN_ROOT=/path/to/checkout python -m unittest tests.test_no_leaked_secrets -v
"""
import os
import re
import subprocess
import unittest

ROOT = os.environ.get("LEAK_SCAN_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Netscape cookie file: header line, or a tab-separated row with 7 fields whose 2nd/4th are TRUE/FALSE
COOKIE_HEADER = re.compile(r"^# (Netscape )?HTTP Cookie File", re.M)
COOKIE_ROW = re.compile(r"^(#HttpOnly_)?\.?[A-Za-z0-9.-]+\t(TRUE|FALSE)\t/[^\t]*\t(TRUE|FALSE)\t\d+\t[^\t]+\t", re.M)

# NAME=value where value is long and is not an obvious placeholder
ENV_SECRET = re.compile(
    r"^\s*(?:export\s+)?([A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD))\s*=\s*[\"']?([^\s\"'#]{16,})",
    re.M,
)
PLACEHOLDER = re.compile(r"^(your[-_]|<|\$\{|xxx|changeme|change-me|example|dummy|test|placeholder)", re.I)
KEY_SHAPES = [
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b"),
    re.compile(r"\bpcsk_[A-Za-z0-9_]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".mp4", ".mp3", ".wav", ".pdf", ".ico", ".woff", ".woff2", ".ttf")
MAX_BYTES = 5_000_000


def tracked_files():
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def read_text(rel):
    path = os.path.join(ROOT, rel)
    if rel.lower().endswith(SKIP_SUFFIXES) or not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
        return None
    with open(path, "rb") as f:
        data = f.read()
    if b"\0" in data[:4096]:
        return None
    return data.decode("utf-8", "replace")


class NoLeakedSecrets(unittest.TestCase):
    def test_scan_sees_files(self):
        # guard against a scan that silently reads nothing
        self.assertGreater(len(tracked_files()), 10)

    def test_no_cookie_exports_tracked(self):
        bad = []
        for rel in tracked_files():
            name = os.path.basename(rel).lower()
            if "cookie" in name and name.endswith((".txt", ".bak", ".txt.bak")):
                bad.append(rel + " (file name)")
                continue
            text = read_text(rel)
            if text and (COOKIE_HEADER.search(text) or len(COOKIE_ROW.findall(text)) >= 3):
                bad.append(rel + " (cookie rows)")
        self.assertEqual(bad, [], "browser cookie export tracked in git")

    def test_no_live_looking_keys_tracked(self):
        bad = []
        for rel in tracked_files():
            if rel.startswith("tests/test_no_leaked_secrets"):
                continue
            text = read_text(rel)
            if not text:
                continue
            for m in ENV_SECRET.finditer(text):
                if not PLACEHOLDER.match(m.group(2)):
                    bad.append("%s: %s=<value>" % (rel, m.group(1)))
            for shape in KEY_SHAPES:
                if shape.search(text):
                    bad.append("%s: %s" % (rel, shape.pattern[:20]))
        self.assertEqual(bad, [], "secret-looking values tracked in git (values not shown)")


if __name__ == "__main__":
    unittest.main()
