"""Offline privacy triage for articles, embedded ZIPs and attachments. No extraction."""
import argparse
import base64
import html
import io
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import urllib.parse
import zipfile

TERMS = Path.home()/".config/article-editor/private-terms.txt"
MAX = 32*1024*1024
RULES = {
    "absolute personal path":r"(?i)(?:file:[/]+|/(?:users|home|run/user|private/var|volumes)/[^\s<>]+|[a-z]:[\\/]+users[\\/]+[^\s<>]+)",
    "private network path":r"(?i)/(?:mnt|media)/[a-z0-9_-]+(?:/|(?=[\s'\"`<]|$))|\\\\[a-z0-9_-]+\\",
    "email address":r"(?i)\b[\w.%+-]+@(?!example\.(?:invalid|com|org)\b)[\w.-]+\.[a-z]{2,}\b",
    "network address":r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])|(?i:\b[a-z0-9_-]+\.(?:local|internal|lan|corp)\b)",
    "private URL or access query":r"(?i)(?:https?|ssh|smb)://[^/\s]*@|[?&](?:token|sig|signature|key|auth|x-amz-signature)=",
    "secret-like assignment":r"(?i)(?:api[_-]?key|auth[_-]?token|password|secret|authorization)['\"]?\s*[:=]\s*['\"]?[^\s'\"]{6,}|-----BEGIN [\w ]*PRIVATE KEY-----|\b(?:ghp_|sk-)[\w-]{15,}",
    "personal identifier":r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b|(?<!\w)\+?\d{1,2}[- .]\d{3}[- .]\d{3}[- .]\d{4}\b",
    "hidden author metadata":r"(?i)(?:name\s*=\s*['\"](?:author|creator|publisher)['\"]|(?:^|\n)(?:author|creator|owner)\s*:\s*\S)",
}
EMBED = re.compile(r'data:([^,\s<>"\']+),([a-z0-9+/_=-]+)',re.I)
def patterns():
    checks={key:re.compile(value) for key,value in RULES.items()}
    if TERMS.exists():
        if TERMS.is_symlink() or TERMS.stat().st_uid!=os.getuid() or TERMS.stat().st_mode&0o077:
            raise ValueError("Private term list must be owner-only and mode 600")
        terms=[re.escape(x.strip()) for x in TERMS.read_text().splitlines() if x.strip() and not x.startswith('#')]
        if terms:
            checks["private term"]=re.compile(r"(?<![\w])(?:"+"|".join(terms)+r")(?![\w])",re.I)
    return checks

def text_findings(text,checks):
    for number,line in enumerate(text.splitlines(),1):
        cooked=html.unescape(urllib.parse.unquote(line))
        for why,regex in checks.items():
            if regex.search(cooked) or (line!=cooked and regex.search(line)):
                yield number,why

class Scanner:
    def __init__(self):
        self.checks=patterns()
        self.issues=set()
        self.objects=0
        self.bytes=0
    def flag(self,where,why):
        self.issues.add((where,why))
    def text(self,s,where):
        for num,why in text_findings(s,self.checks):
            self.flag(f"{where}, line {num}",why)
    def visit(self,data,where,depth=0):
        self.objects+=1
        self.bytes+=len(data)
        if depth>4 or self.objects>600 or self.bytes>MAX*3:
            self.flag(where,"inspection limit exceeded")
            return
        if data.startswith(b'PK') or zipfile.is_zipfile(io.BytesIO(data)):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                self.text(archive.comment.decode("utf-8","replace"),where+" comment")
                seen=set()
                for n,item in enumerate(archive.infolist(),1):
                    label=f"{where}/member {n}"
                    if n>500 or self.bytes>MAX*3:
                        self.flag(where,"archive too large to inspect")
                        break
                    self.text(item.filename,label+" name")
                    self.text(item.comment.decode("utf-8","replace"),label+" comment")
                    if item.extra:self.flag(label,"inspect archive metadata")
                    path=PurePosixPath(item.filename)
                    if (path.is_absolute() or ".." in path.parts or "\\" in item.filename or
                        stat.S_ISLNK(item.external_attr>>16) or item.filename.casefold() in seen):
                        self.flag(label,"link, ambiguous or unsafe archive path")
                        continue
                    seen.add(item.filename.casefold())
                    if item.is_dir():continue
                    if item.flag_bits & 1 or item.file_size>MAX:
                        self.flag(label,"encrypted or oversized member")
                        continue
                    with archive.open(item) as f:content=f.read(MAX+1)
                    if len(content)>MAX:self.flag(label,"oversized member")
                    else:self.visit(content,label,depth+1)
            return
        try:
            if b'\0' in data or data.startswith(b'%PDF'):
                self.flag(where,"binary or PDF requires separate inspection")
                return
            value=data.decode('utf-8-sig')
        except UnicodeError:
            self.flag(where,"binary requires separate inspection")
            return
        def nested(m):
            mime,body=m.groups()
            label=where+"/embedded"
            if mime.lower().endswith(';base64'):
                try:payload=base64.b64decode(body,validate=True)
                except ValueError:self.flag(label,"unreadable base64")
                else:self.visit(payload,label,depth+1)
                return "[embedded]"
            self.flag(label,"inspect data URL")
            return m.group(0)
        self.text(EMBED.sub(nested,value),where)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files",nargs="+",type=Path)
    args=parser.parse_args()
    checker=Scanner()
    if not TERMS.exists():print("No private terms configured. Check personal names manually.")
    for n,p in enumerate(args.files,1):
        label=f"file {n}"
        checker.text(p.name,label+" name")
        try:
            if p.is_symlink() or not p.is_file() or p.stat().st_size>MAX:
                checker.flag(label,"provide a regular file under 32 MiB")
                continue
            checker.visit(p.read_bytes(),label)
        except (OSError,RuntimeError,ValueError,zipfile.BadZipFile,EOFError):
            checker.flag(label,"inspection incomplete")
    for place,why in sorted(checker.issues):print(place,why)
    print(f"Inspected {checker.objects} objects. {len(checker.issues)} items for human review. Manual context and visual review still required.")
    return int(bool(checker.issues))

if __name__=="__main__":
    sys.exit(main())
