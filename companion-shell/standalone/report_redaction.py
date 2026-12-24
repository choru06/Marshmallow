#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mask personal values in diagnostic text before a user shares it.

Pure functions only: the caller supplies the home directory, user name and
host name (``Redactor.from_environment`` reads them for the real report).
Over-masking is preferred to a leak; the report still asks the user to review
the result before sharing.
"""
import re

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Counted categories, in the order the report lists them.
LABELS = {
    "secret": "비밀값(토큰·비밀번호·쿠키 등)",
    "email": "이메일 주소",
    "title": "창·앱 제목과 앱 식별자",
    "network": "Wi-Fi·네트워크 이름",
    "home": "홈 폴더 경로",
    "path": "다른 사용자·이동식 저장장치 경로",
    "mac": "MAC 주소",
    "ip": "IP 주소",
    "host": "호스트 이름",
    "user": "사용자 이름",
}

# Values the shell or compositor may print as key=value, key: value or "key": "value".
_VALUE = r'(?:Some\("(?:[^"\\\n]|\\.)*"\)|"(?:[^"\\\n]|\\.)*"|\'[^\'\n]*\'|[^\s,;)}\]]+)'
_SEP = r'["\']?\s*[=:]\s*'
SECRET_KEY = (r'[A-Za-z0-9_.-]*(?:key|secret|token|password|passwd|passphrase|psk|cookie|'
              r'credential|credentials|auth|authorization|session[_-]?id|private)')
SECRET_PAIR = re.compile(r'(?i)(?P<key>["\']?\b' + SECRET_KEY + r')(?P<sep>' + _SEP + r')(?P<value>'
                         + r'(?:bearer|basic|token)\s+\S+|' + _VALUE + r')')
# Command-line options whose next word is the value: --password VALUE, -token VALUE.
# A following option ("--password --confirm") is not a value.
SECRET_OPTION = re.compile(r'(?i)(?P<key>(?<![\w-])--?' + SECRET_KEY + r')(?P<sep>\s+)(?P<value>(?!--)(?:'
                           + r'(?:bearer|basic|token)\s+\S+|' + _VALUE + r'))')
BEARER = re.compile(r'(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}')
JWT = re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}')
URL_CREDENTIALS = re.compile(r'(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@')
EMAIL = re.compile(r'(?i)\b[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b')
TITLE_PAIR = re.compile(r'(?i)(?P<key>["\']?\b(?:title|window[_-]?title|app[_-]?id|appid|wm[_-]?class|'
                        r'class|app[_-]?name|desktop[_-]?entry|summary|body)\b)(?P<sep>' + _SEP + r')(?P<value>' + _VALUE + r')')
NETWORK_PAIR = re.compile(r'(?i)(?P<key>["\']?\b(?:e?ssid|bssid|network(?:[_-]?name)?|wifi(?:[_-]?name)?|'
                          r'con(?:nection)?[_-](?:id|name)|access[_-]?point|ap[_-]?name|hotspot)\b)'
                          r'(?P<sep>' + _SEP + r')(?P<value>' + _VALUE + r')')
OTHER_HOME = re.compile(r'(?<![\w.~-])(?P<prefix>/(?:home|Users|var/home))/(?!<)[^\s"\'`]+')
MEDIA = re.compile(r'(?<![\w.~-])(?P<prefix>/(?:run/media|media|mnt))/[^\s"\'`]+')
MAC = re.compile(r'(?i)(?<![0-9a-f:])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f:])')
IPV4 = re.compile(r'(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)'
                  r'(?:/\d{1,2})?(?![\d.])')
# Only compressed (::) or full eight-group forms: clock times such as 10:11:12 stay.
IPV6 = re.compile(r'(?i)(?<![\w:])(?:(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}|'
                  r'(?:[0-9a-f]{1,4}:){1,7}:(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*)?|'
                  r'::(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*))(?:%[\w.-]+)?(?:/\d{1,3})?(?![\w:])')

# Directories under the home folder whose names describe Marshmallow itself,
# not the user's files. Anything else becomes "~/<사용자 경로>".
SAFE_HOME_PREFIXES = (
    ".local/share/marshmallow-laptop", ".local/share/marshmallow-standalone",
    ".local/share/marshmallow-touch", ".local/state/marshmallow", ".config/marshmallow",
    ".cache/marshmallow", ".local/share/marshmallow",
)
# Common host and account names that identify nobody; masking them would
# only hide the product's own name or ordinary words.
GENERIC_HOSTS = {"localhost", "localhost.localdomain", "localdomain", ""}
GENERIC_USERS = {"root", "user", "admin", "guest", "marshmallow", "linux", "live"}
MASK = {
    "secret": "<비밀값>", "email": "<이메일>", "title": '"<가림>"', "network": '"<네트워크>"',
    "home": "~", "path": "<사용자 경로>", "mac": "<MAC>", "ip": "<IP>", "host": "<호스트>",
    "user": "<사용자>",
}


def _clean_home(home):
    home = (home or "").rstrip("/")
    # "/" or a relative value would turn every absolute path into a match.
    if not home.startswith("/") or home.count("/") < 2:
        return ""
    return home


class Redactor:
    """Mask personal values; ``counts`` records how many of each were masked."""

    def __init__(self, *, home="", user="", hostname="", keep=()):
        """``keep`` lists words (for example the OS ID) never masked as host or user names."""
        keep = {word.lower() for word in keep if word} | GENERIC_HOSTS
        self.home = _clean_home(home)
        self.user = "" if (user or "").lower() in keep | GENERIC_USERS else (user or "")
        host = (hostname or "").strip().lower()
        self.hosts = sorted({host, host.split(".")[0]} - keep, key=len, reverse=True)
        self.counts = dict.fromkeys(LABELS, 0)
        if self.home:
            self._home = re.compile(r'(?<![\w.~-])' + re.escape(self.home) + r'(?P<rest>/[^\s"\'`]*)?(?![\w.-])')
        else:
            self._home = None
        # A very short user name ("a") would mangle ordinary words; paths still hide it.
        if len(self.user) >= 3:
            self._user = re.compile(r'(?<![\w.-])' + re.escape(self.user) + r'(?![\w-])', re.IGNORECASE)
        else:
            self._user = None
        self._hosts = [re.compile(r'(?<![\w.-])' + re.escape(host) + r'(?![\w-])', re.IGNORECASE)
                       for host in self.hosts if len(host) >= 2]

    @classmethod
    def from_environment(cls, environ, *, user="", hostname="", keep=()):
        return cls(home=environ.get("HOME", ""), user=user or environ.get("USER") or environ.get("LOGNAME", ""),
                   hostname=hostname, keep=keep)

    def _sub(self, kind, pattern, replacement, text):
        def replace(match):
            self.counts[kind] += 1
            return replacement(match) if callable(replacement) else replacement
        return pattern.sub(replace, text)

    def _pair(self, kind):
        def replace(match):
            return match.group("key") + match.group("sep") + MASK[kind]
        return replace

    def _home_path(self, match):
        rest = (match.group("rest") or "").lstrip("/")
        if not rest:
            return "~"
        for prefix in SAFE_HOME_PREFIXES:
            if rest == prefix or rest.startswith(prefix + "/"):
                return "~/" + rest
        return "~/<사용자 경로>"

    def text(self, value):
        """Return ``value`` with personal values masked (not a reversible mapping)."""
        if not isinstance(value, str):
            value = str(value)
        text = ANSI.sub("", value)
        text = CONTROL.sub("", text)
        text = self._sub("secret", URL_CREDENTIALS, lambda m: m.group(1) + "<비밀값>@", text)
        text = self._sub("secret", SECRET_PAIR, self._pair("secret"), text)
        text = self._sub("secret", SECRET_OPTION, self._pair("secret"), text)
        text = self._sub("secret", BEARER, lambda m: m.group(1) + " <비밀값>", text)
        text = self._sub("secret", JWT, MASK["secret"], text)
        text = self._sub("email", EMAIL, MASK["email"], text)
        text = self._sub("title", TITLE_PAIR, self._pair("title"), text)
        text = self._sub("network", NETWORK_PAIR, self._pair("network"), text)
        if self._home is not None:
            text = self._sub("home", self._home, self._home_path, text)
        text = self._sub("path", OTHER_HOME, lambda m: m.group("prefix") + "/" + MASK["path"], text)
        text = self._sub("path", MEDIA, lambda m: m.group("prefix") + "/" + MASK["path"], text)
        text = self._sub("mac", MAC, MASK["mac"], text)
        text = self._sub("ip", IPV6, MASK["ip"], text)
        text = self._sub("ip", IPV4, MASK["ip"], text)
        for pattern in self._hosts:
            text = self._sub("host", pattern, MASK["host"], text)
        if self._user is not None:
            text = self._sub("user", self._user, MASK["user"], text)
        return text

    def value(self, data):
        """Mask every string, key included, in JSON-like data."""
        if isinstance(data, str):
            return self.text(data)
        if isinstance(data, dict):
            return {self.text(key) if isinstance(key, str) else key: self.value(item) for key, item in data.items()}
        if isinstance(data, (list, tuple)):
            return [self.value(item) for item in data]
        return data

    def summary(self):
        """Korean labels of the masked categories with counts, in a stable order."""
        return [(LABELS[kind], count) for kind, count in self.counts.items() if count]
