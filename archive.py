"""Rolling HTML archive. Only the dedicated archive-data branch is rewritten."""
import argparse, datetime as dt, gzip, hashlib, json, os, re, shutil, subprocess, tempfile
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.request import urlopen

BRANCH = "refs/heads/archive-data"
URL = "https://mokabe1983.github.io/us-market-dashboard/"
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
class Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.p = []
        self.in_p = False
        self.rows = []
        self.row = None
        self.cell = None
        self.chart_count = 0
    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.in_p = True
            self.p.append("")
        if tag == "tr": self.row = []
        if tag == "td" and self.row is not None: self.cell = ""
        if tag == "div" and "plotly-graph-div" in dict(attrs).get("class", "").split():
            self.chart_count += 1
    def handle_data(self, data):
        if self.in_p: self.p[-1] += data
        if self.cell is not None: self.cell += data
    def handle_endtag(self, tag):
        if tag == "p": self.in_p = False
        if tag == "td" and self.cell is not None:
            self.row.append(self.cell.strip())
            self.cell = None
        if tag == "tr" and self.row is not None:
            if self.row: self.rows.append(self.row)
            self.row = None

def inspect_html(raw):
    p = Parser()
    p.feed(raw.decode("utf-8"))
    header = next((v for v in p.p if "対象営業日:" in v), "")
    m = re.search(r"対象営業日:\s*(\d{4}-\d{2}-\d{2}).*?取得済み\s*(\d+)/(\d+).*?取得失敗（キャッシュ使用含む）:\s*(.*)$", header)
    if not m or len(p.rows) != int(m[3]) or p.chart_count == 0:
        raise ValueError("Unexpected dashboard HTML")
    day = dt.date.fromisoformat(m[1])
    total = int(m[3])
    fresh = sum(len(row) >= 7 and row[1] == day.isoformat() for row in p.rows)
    status = "complete" if fresh == total and int(m[2]) == total and m[4].strip() == "なし" else "partial"
    return {"date":day.isoformat(), "total":total, "fresh":fresh, "available":int(m[2]),
            "status":status, "charts":p.chart_count, "header":header}

def cutoff_date(today):
    try: return today.replace(year=today.year-3)
    except ValueError: return today.replace(year=today.year-3, day=28)

def load_index(folder):
    f = folder/"index.json"
    if not f.exists():
        if list(folder.glob("*.html.gz")): raise ValueError("Missing archive manifest")
        return {}
    data = json.loads(f.read_text())
    entries = {}
    for item in data["days"]:
        day = item["date"]
        if not DATE.fullmatch(day) or dt.date.fromisoformat(day).isoformat() != day:
            raise ValueError("Invalid manifest date")
        file = folder/(day+".html.gz")
        if not file.is_file() or file.stat().st_size != item["bytes"]:
            raise ValueError("Archive missing or truncated: "+day)
        entries[day] = item
    if len(entries) != len(data["days"]): raise ValueError("Duplicate dates")
    if {p.name for p in folder.glob("*.html.gz")} != {d+".html.gz" for d in entries}:
        raise ValueError("Unexpected archive files")
    return entries

def add_snapshot(folder, entries, raw, today):
    info = inspect_html(raw)
    day = info["date"]
    if not cutoff_date(today) <= dt.date.fromisoformat(day) <= today:
        raise ValueError("Snapshot outside retention window: "+day)
    old = entries.get(day)
    digest = hashlib.sha256(raw).hexdigest()
    # A saved day becomes immutable once a later trading day is saved.
    if old and day < max(entries):
        print("Preserved closed trading day", day)
        return False
    quality = (info["status"] == "complete", info["fresh"], info["available"])
    if old:
        old_quality = (old["status"] == "complete", old["fresh"], old["available"])
        # The header contains a sortable JST timestamp. Never replace a better
        # snapshot, or roll equal-quality data back to an older generation.
        stamp = lambda header: re.search(r"更新時刻（日本時間）:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", header)
        a, b = stamp(info["header"]), stamp(old["header"])
        newer = a and b and a[1] >= b[1]
        if (digest == old["sha256"] or quality < old_quality or
                (quality == old_quality and not (info["status"] == "complete" and newer))):
            print("Preserved existing snapshot", day)
            return False
    packed = gzip.compress(raw, compresslevel=9, mtime=0)
    assert gzip.decompress(packed) == raw
    f = folder/(day+".html.gz")
    f.write_bytes(packed)
    entries[day] = dict(info, bytes=len(packed), sha256=digest)
    print("Saved", day, info["status"], len(packed), "bytes")
    return True

def prune(folder, entries, today):
    cut = cutoff_date(today).isoformat()
    for day in sorted(entries):
        if day < cut:
            (folder/(day+".html.gz")).unlink()
            del entries[day]
            print("Expired",day)
    return cut

def write_index(folder, entries, today):
    result = {"version":1,"retention_years":3,"cutoff":cutoff_date(today).isoformat(),
              "days":[entries[d] for d in sorted(entries,reverse=True)]}
    (folder/"index.json").write_text(json.dumps(result,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    size = sum(e["bytes"] for e in entries.values())
    print("Archive:",len(entries),"days,",size,"bytes")
    if size > 500_000_000: print("::warning::Archive exceeds 500 MB")
    if size > 850_000_000: raise ValueError("Archive nearing Pages limit")

def git(*args, cwd=None, env=None, check=True, **kw):
    return subprocess.run(["git",*args],cwd=cwd,env=env,check=check,**kw)

def retrieve(repo, folder):
    r = git("ls-remote","--heads","origin",BRANCH,cwd=repo,capture_output=True,text=True)
    old = r.stdout.split()[0] if r.stdout.strip() else ""
    if old:
        git("fetch","--depth=1","origin",BRANCH,cwd=repo)
        actual = git("rev-parse","FETCH_HEAD",cwd=repo,capture_output=True,text=True).stdout.strip()
        if actual != old: raise ValueError("Concurrent archive update")
        # Extract only tracked, flat history files (no arbitrary paths).
        names = git("ls-tree","--name-only",actual,cwd=repo,capture_output=True,text=True).stdout.splitlines()
        for name in names:
            if name != "index.json" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.html\.gz",name):
                raise ValueError("Unexpected tracked archive file")
        # Use checkout-index instead of a separate git checkout.
        with tempfile.TemporaryDirectory() as temp:
            env=dict(os.environ,GIT_INDEX_FILE=str(Path(temp)/"index"))
            git("read-tree",actual,cwd=repo,env=env)
            git("checkout-index","-a","--prefix="+str(folder.resolve())+"/",cwd=repo,env=env)
    return old

def persist(repo, folder, old):
    gd = git("rev-parse","--absolute-git-dir",cwd=repo,capture_output=True,text=True).stdout.strip()
    with tempfile.TemporaryDirectory() as temp:
        env=dict(os.environ,GIT_INDEX_FILE=str(Path(temp)/"index"),GIT_AUTHOR_NAME="dashboard-archive",
                 GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com",
                 GIT_COMMITTER_NAME="dashboard-archive",GIT_COMMITTER_EMAIL="41898282+github-actions[bot]@users.noreply.github.com")
        args=["--git-dir="+gd,"--work-tree="+str(folder.resolve())]
        git(*args,"add","-A","--",".",cwd=folder,env=env)
        tree=git(*args,"write-tree",cwd=folder,env=env,capture_output=True,text=True).stdout.strip()
        if old and tree == git("rev-parse",old+"^{tree}",cwd=repo,capture_output=True,text=True).stdout.strip():
            print("Archive unchanged")
            return
        # Parentless snapshot limits reachable history to the rolling three-year window.
        new=git("commit-tree",tree,"-m","Rolling market archive",cwd=repo,env=env,capture_output=True,text=True).stdout.strip()
        git("push","--force-with-lease="+BRANCH+":"+old,"origin",new+":"+BRANCH,cwd=repo)
        print("Persisted archive",new)

def publish(site, folder):
    # Both views use the exact same saved HTML bytes. Only the navigation
    # block is added to the live view; no tables or charts are regenerated.
    entries = load_index(folder)
    day = max(entries)
    f = site/"index.html"
    candidate = f.read_bytes()
    info = inspect_html(candidate)
    selected = gzip.decompress((folder/(day+".html.gz")).read_bytes())
    if hashlib.sha256(selected).hexdigest() != entries[day]["sha256"]:
        raise ValueError("Selected archive checksum mismatch")
    if inspect_html(selected)["date"] != day:
        raise ValueError("Selected archive date mismatch")
    notice = ""
    if candidate != selected:
        notice = '<p style="color:#ffd27f">最新の再取得結果は採用せず、保存済みのデータを表示しています。更新時刻をご確認ください。</p>'
        print("Retaining saved dashboard instead of candidate:", info["header"])
    nav = ('<div id="archive-nav" style="padding:10px;border:1px solid #455064;border-radius:8px">'
           '<a href="./history/">📅 過去3年間の市場履歴を見る</a>'+notice+'</div>').encode("utf-8")
    if b"</h1>" not in selected:
        raise ValueError("Dashboard heading missing")
    # Verify after writing, byte for byte, including all chart payloads.
    rendered = selected.replace(b"</h1>",b"</h1>"+nav,1)
    f.write_bytes(rendered)
    if f.read_bytes().replace(nav,b"",1) != selected:
        raise ValueError("Live/archive HTML mismatch")
    dest=site/"history"
    shutil.copytree(folder,dest,dirs_exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("history.html"),dest/"index.html")
    if gzip.decompress((dest/(day+".html.gz")).read_bytes()) != selected:
        raise ValueError("Published archive mismatch")
    print("Verified live/archive byte equality (excluding navigation):",day,entries[day]["sha256"])

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--site",type=Path,default=Path("site"))
    ap.add_argument("--local-only",action="store_true")
    ap.add_argument("--seed",action="store_true")
    ap.add_argument("--read-only",action="store_true",help="Retrieve real archive but never persist")
    args=ap.parse_args()
    repo=Path.cwd()
    today=dt.datetime.now(ZoneInfo("America/New_York")).date()
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)/"archive"; folder.mkdir()
        old="" if args.local_only else retrieve(repo,folder)
        entries=load_index(folder)
        if not entries and args.seed:
            try:
                with urlopen(URL,timeout=20) as f: raw=f.read(5_000_000)
                add_snapshot(folder,entries,raw,today)
            except Exception as e: print("::warning::Initial live snapshot unavailable:",e)
        add_snapshot(folder,entries,(args.site/"index.html").read_bytes(),today)
        prune(folder,entries,today)
        write_index(folder,entries,today)
        publish(args.site,folder)
        if not (args.local_only or args.read_only): persist(repo,folder,old)

if __name__ == "__main__": main()
